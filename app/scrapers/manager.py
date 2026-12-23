from __future__ import annotations

import asyncio
import hashlib
import re
from typing import Any
from urllib.parse import urlparse

import httpx

from app.db import db_session, get_all_settings, utc_now_iso
from app.scrapers.ats import (
    USER_AGENT,
    detect_ats_from_url,
    fetch_ashby,
    fetch_generic_career_page,
    fetch_greenhouse,
    fetch_lever,
    fetch_simplify_newgrad,
    fetch_smartrecruiters,
    fetch_workday,
    fetch_yc_jobs,
)
from app.services.skills import _SENIOR_MID_TITLE_RE, classify_experience_level, is_us_location


def classify_role(title: str, department: str = "") -> str:
    """Categorize a job title broadly across Tech, Healthcare, Energy, Finance, and Industrial roles."""
    t = title.lower()
    if any(k in t for k in ("technical program manager", "tpm", "program manager", "program coordinator")):
        return "Program Manager"
    if any(k in t for k in ("project manager", "project coordinator", "delivery manager", "scrum master")):
        return "Project Manager"
    if any(k in t for k in ("ux research", "user research", "product design", "ux design", "ui/ux", "interaction design", "ux engineer", "design technologist")):
        return "UX / Design / Research"
    if any(k in t for k in ("solutions engineer", "forward deployed", "implementation", "consultant", "customer engineer", "sales engineer", "solutions architect")):
        return "Solutions / Consulting"
    if any(k in t for k in ("data scientist", "machine learning", "ml engineer", "ai engineer", "ai evaluation", "model evaluation", "analytics engineer", "research scientist")):
        return "Data / ML / AI"
    if any(k in t for k in ("product analyst", "data analyst", "business analyst", "bi analyst", "operations analyst", "financial analyst", "risk analyst", "research analyst", "analytics", "business intelligence", "analyst")):
        return "Analyst"
    if any(k in t for k in ("product manager", "product lead", "head of product", "vp product", "group product", "associate product", "apm", "product operations", "product ops")):
        return "Product Manager"
    if any(k in t for k in ("clinical", "nurse", "pharmac", "medical", "patient", "health specialist", "epidemiol", "regulatory")):
        return "Healthcare / Clinical"
    if any(k in t for k in ("strategy & operations", "strategy and operations", "bizops", "business operations")):
        return "Strategy & Ops"
    if any(k in t for k in ("software engineer", "frontend", "backend", "full stack", "fullstack", "developer", "systems engineer", "platform engineer", "site reliability", "devops")):
        return "Software / Engineering"
    if any(k in t for k in ("operations", "coordinator", "specialist", "logistics", "supply chain", "customer success", "onboarding", "support")):
        return "Operations"
    d = department.lower()
    if "product" in d and "engineer" not in t and "design" not in t:
        return "Product Manager"
    return "Other"


def matches_target_roles(title: str, department: str, role_keywords: list[str]) -> bool:
    t = title.lower()
    # Quick exclusion for obviously unrelated IC engineering/legal/sales roles unless title explicitly says PM/analyst/etc.
    if not role_keywords:
        return True
    for kw in role_keywords:
        kw_clean = kw.strip().lower()
        if not kw_clean:
            continue
        if len(kw_clean) <= 4:
            if re.search(rf"\b{re.escape(kw_clean)}\b", t):
                return True
        elif kw_clean in t:
            return True
    return False


def make_dedup_hash(company_name: str, title: str, location: str) -> str:
    def norm(s: str) -> str:
        return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()

    key = f"{norm(company_name)}|{norm(title)}|{norm(location)}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def guess_company_name(url_or_slug: str) -> str:
    s = url_or_slug.strip()
    if s.startswith("http"):
        parsed = urlparse(s)
        detected = detect_ats_from_url(s)
        if detected:
            return detected[1].replace("-", " ").replace("_", " ").title()
        host = parsed.netloc.lower().removeprefix("www.").removeprefix("careers.").removeprefix("jobs.")
        name = host.split(".")[0]
        return name.replace("-", " ").title()
    return s.replace("-", " ").replace("_", " ").title()


async def detect_company_source(url_or_slug: str, preferred_ats: str | None = None) -> tuple[str, str, str]:
    """Return (ats_type, slug_or_url, guessed_name) from user input."""
    cleaned = url_or_slug.strip()
    if preferred_ats in ("greenhouse", "lever", "ashby", "workday", "smartrecruiters", "generic") and cleaned:
        return preferred_ats, cleaned, guess_company_name(cleaned)

    if cleaned.startswith("http://") or cleaned.startswith("https://"):
        detected = detect_ats_from_url(cleaned)
        if detected:
            ats_type, slug = detected
            if ats_type == "workday":
                return ats_type, slug, guess_company_name(cleaned)
            return ats_type, slug, slug.replace("-", " ").replace("_", " ").title()
        return "generic", cleaned, guess_company_name(cleaned)

    # Bare slug: probe Greenhouse -> Ashby -> Lever
    slug = cleaned.lower().strip("/")
    async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
        for ats_type, fn in (("greenhouse", fetch_greenhouse), ("ashby", fetch_ashby), ("lever", fetch_lever)):
            try:
                jobs = await fn(client, slug)
                if jobs is not None:
                    return ats_type, slug, slug.replace("-", " ").title()
            except Exception:
                continue
    return "greenhouse", slug, slug.replace("-", " ").title()


async def _scrape_one_company(
    client: httpx.AsyncClient,
    company: dict[str, Any],
    role_keywords: list[str],
    filter_to_target: bool,
) -> dict[str, Any]:
    cid = company["id"]
    name = company["name"]
    ats_type = company["ats_type"]
    slug_or_url = company["slug_or_url"]
    now = utc_now_iso()

    try:
        upgraded_ats: tuple[str, str] | None = None
        if slug_or_url == "simplify://new-grad-positions":
            raw_jobs = await fetch_simplify_newgrad(client)
        elif slug_or_url == "yc://ycombinator-jobs":
            raw_jobs = await fetch_yc_jobs(client)
        elif ats_type == "greenhouse":
            raw_jobs = await fetch_greenhouse(client, slug_or_url)
        elif ats_type == "lever":
            raw_jobs = await fetch_lever(client, slug_or_url)
        elif ats_type == "ashby":
            raw_jobs = await fetch_ashby(client, slug_or_url)
        elif ats_type == "workday":
            raw_jobs = await fetch_workday(client, slug_or_url)
        elif ats_type == "smartrecruiters":
            raw_jobs = await fetch_smartrecruiters(client, slug_or_url)
        else:
            raw_jobs, upgraded_ats = await fetch_generic_career_page(client, slug_or_url)

        if filter_to_target:
            filtered = [j for j in raw_jobs if matches_target_roles(j["title"], j.get("department", ""), role_keywords)]
        else:
            filtered = raw_jobs

        added = 0
        updated = 0
        seen_hashes: set[str] = set()

        with db_session() as conn:
            if upgraded_ats:
                new_ats, new_slug = upgraded_ats
                # Avoid UNIQUE constraint collision if upgraded slug already exists
                conflict = conn.execute(
                    "SELECT id FROM companies WHERE slug_or_url = ? AND id != ?", (new_slug, cid)
                ).fetchone()
                if not conflict:
                    conn.execute(
                        "UPDATE companies SET ats_type = ?, slug_or_url = ? WHERE id = ?",
                        (new_ats, new_slug, cid),
                    )

            for j in filtered:
                job_company = (j.get("company_name") or name).strip()
                h = make_dedup_hash(job_company, j["title"], j.get("location", ""))
                if h in seen_hashes:
                    continue
                seen_hashes.add(h)
                category = classify_role(j["title"], j.get("department", ""))
                if j.get("force_experience_level") and not _SENIOR_MID_TITLE_RE.search(j["title"]):
                    exp_level, req_years = str(j["force_experience_level"]), 0
                else:
                    exp_level, req_years = classify_experience_level(j["title"], j.get("description_text", ""))
                us_flag = 1 if is_us_location(j.get("location", ""), j["title"], j.get("description_text", "")) else 0
                existing = conn.execute("SELECT id FROM jobs WHERE dedup_hash = ?", (h,)).fetchone()
                if existing:
                    conn.execute(
                        """
                        UPDATE jobs
                        SET url = ?, location = ?, description_text = ?, department = ?, remote_type = ?,
                            posted_at = COALESCE(?, posted_at), last_seen_at = ?, is_active = 1,
                            role_category = ?, experience_level = ?, required_years = ?, is_us = ?
                        WHERE id = ?
                        """,
                        (
                            j["url"],
                            j.get("location", ""),
                            j.get("description_text", ""),
                            j.get("department", ""),
                            j.get("remote_type", "unknown"),
                            j.get("posted_at"),
                            now,
                            category,
                            exp_level,
                            req_years,
                            us_flag,
                            existing["id"],
                        ),
                    )
                    updated += 1
                else:
                    conn.execute(
                        """
                        INSERT INTO jobs (
                            external_id, company_id, company_name, title, location, remote_type,
                            department, url, description_text, posted_at, first_seen_at, last_seen_at,
                            is_active, role_category, experience_level, required_years, is_us, dedup_hash
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, ?)
                        """,
                        (
                            j.get("external_id", ""),
                            cid,
                            job_company,
                            j["title"],
                            j.get("location", ""),
                            j.get("remote_type", "unknown"),
                            j.get("department", ""),
                            j["url"],
                            j.get("description_text", ""),
                            j.get("posted_at"),
                            now,
                            now,
                            category,
                            exp_level,
                            req_years,
                            us_flag,
                            h,
                        ),
                    )
                    added += 1

            # Mark previously active jobs from this company that disappeared as inactive
            if seen_hashes:
                placeholders = ",".join("?" for _ in seen_hashes)
                conn.execute(
                    f"""
                    UPDATE jobs SET is_active = 0
                    WHERE company_id = ? AND is_active = 1 AND dedup_hash NOT IN ({placeholders})
                    """,
                    (cid, *seen_hashes),
                )
            else:
                conn.execute(
                    "UPDATE jobs SET is_active = 0 WHERE company_id = ? AND is_active = 1",
                    (cid,),
                )

            conn.execute(
                """
                UPDATE companies
                SET last_scraped_at = ?, last_status = 'ok', last_error = NULL, job_count = ?
                WHERE id = ?
                """,
                (now, len(seen_hashes), cid),
            )

        return {
            "company": name,
            "ats_type": upgraded_ats[0] if upgraded_ats else ats_type,
            "status": "ok",
            "total_found": len(raw_jobs),
            "matched_roles": len(seen_hashes),
            "added": added,
            "updated": updated,
            "upgraded_to": upgraded_ats[0] if upgraded_ats else None,
        }
    except Exception as exc:
        err = f"{type(exc).__name__}: {str(exc)[:220]}"
        with db_session() as conn:
            conn.execute(
                "UPDATE companies SET last_scraped_at = ?, last_status = 'error', last_error = ? WHERE id = ?",
                (now, err, cid),
            )
        return {
            "company": name,
            "ats_type": ats_type,
            "status": "error",
            "error": err,
            "added": 0,
            "updated": 0,
            "matched_roles": 0,
        }


async def scrape_all_companies(company_ids: list[int] | None = None) -> dict[str, Any]:
    """Scrape enabled companies concurrently (max 6 in flight) and rescore active resume."""
    settings = get_all_settings()
    role_keywords = settings.get("role_keywords", [])
    filter_to_target = settings.get("filter_to_target_roles", True)

    with db_session() as conn:
        if company_ids:
            placeholders = ",".join("?" for _ in company_ids)
            rows = conn.execute(
                f"SELECT * FROM companies WHERE id IN ({placeholders}) ORDER BY name",
                company_ids,
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM companies WHERE enabled = 1 ORDER BY name").fetchall()
    companies = [dict(r) for r in rows]

    sem = asyncio.Semaphore(12)
    workday_sem = asyncio.Semaphore(2)
    limits = httpx.Limits(max_keepalive_connections=16, max_connections=24)
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(20.0, connect=10.0),
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT},
        limits=limits,
    ) as client:
        async def run_with_sem(comp: dict[str, Any]) -> dict[str, Any]:
            if comp.get("ats_type") == "workday":
                async with workday_sem:
                    await asyncio.sleep(0.4)
                    return await _scrape_one_company(client, comp, role_keywords, filter_to_target)
            async with sem:
                return await _scrape_one_company(client, comp, role_keywords, filter_to_target)

        results = await asyncio.gather(*(run_with_sem(c) for c in companies))

    total_added = sum(r.get("added", 0) for r in results)
    total_updated = sum(r.get("updated", 0) for r in results)
    ok_count = sum(1 for r in results if r["status"] == "ok")
    err_count = sum(1 for r in results if r["status"] == "error")

    # Incremental scoring in a background thread so HTTP requests stay instant while scraping
    from app.services.matcher import score_active_resume_against_all_jobs
    rescored = await asyncio.to_thread(score_active_resume_against_all_jobs, True)

    # Send Discord webhook alerts for newly discovered matching jobs (non-fatal if Discord fails)
    discord_notified = 0
    try:
        from app.services.discord_notify import notify_new_matching_jobs
        discord_notified = await notify_new_matching_jobs()
    except Exception:
        discord_notified = 0

    return {
        "scraped_at": utc_now_iso(),
        "companies_scraped": len(results),
        "companies_ok": ok_count,
        "companies_error": err_count,
        "jobs_added": total_added,
        "jobs_updated": total_updated,
        "matches_scored": rescored,
        "discord_notified": discord_notified,
        "details": results,
    }
