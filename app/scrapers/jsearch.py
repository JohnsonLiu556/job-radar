from __future__ import annotations

from typing import Any

import httpx

from app.db import db_session, get_all_settings, utc_now_iso
from app.scrapers.ats import detect_remote_type
from app.scrapers.manager import classify_role, make_dedup_hash
from app.services.skills import classify_experience_level, is_us_location

JSEARCH_HOST = "jsearch.p.rapidapi.com"
JSEARCH_URL = f"https://{JSEARCH_HOST}/search"
JSEARCH_SOURCE_SLUG = "jsearch://google-for-jobs"


def parse_jsearch_item(item: dict[str, Any]) -> dict[str, Any] | None:
    """Normalize a single JSearch API job dict into Job Radar's job schema."""
    title = (item.get("job_title") or "").strip()
    if not title:
        return None
    company = (item.get("employer_name") or "Unknown Company").strip()
    city = (item.get("job_city") or "").strip()
    state = (item.get("job_state") or "").strip()
    country = (item.get("job_country") or "").strip()
    loc_parts = [p for p in (city, state, country) if p]
    location = ", ".join(loc_parts) or (item.get("job_location") or "").strip()
    is_remote = bool(item.get("job_is_remote"))
    desc = (item.get("job_description") or "").strip()
    url = (item.get("job_apply_link") or item.get("job_google_link") or "").strip()
    if not url:
        return None
    posted_at = item.get("job_posted_at_datetime_utc") or None
    return {
        "external_id": str(item.get("job_id") or ""),
        "company_name": company,
        "title": title,
        "location": location,
        "remote_type": detect_remote_type(title, location, desc, is_remote),
        "department": str(item.get("job_employment_type") or ""),
        "url": url,
        "description_text": desc,
        "posted_at": posted_at,
    }


def _ensure_jsearch_company_id() -> int:
    with db_session() as conn:
        row = conn.execute(
            "SELECT id FROM companies WHERE slug_or_url = ?", (JSEARCH_SOURCE_SLUG,)
        ).fetchone()
        if row:
            return int(row["id"])
        # enabled=0 so the fast 15-30m ATS scraper doesn't hit JSearch; JSearch runs on its own schedule
        cur = conn.execute(
            "INSERT INTO companies (name, ats_type, slug_or_url, industry, enabled) VALUES (?, 'generic', ?, 'Other', 0)",
            ("Google for Jobs (JSearch)", JSEARCH_SOURCE_SLUG),
        )
        return int(cur.lastrowid)


async def run_jsearch_scrape(
    api_key: str | None = None,
    queries: list[str] | None = None,
    date_posted: str = "3days",
) -> dict[str, Any]:
    """Query JSearch (Google for Jobs via RapidAPI), upsert jobs, rescore, and trigger Discord alerts."""
    settings = get_all_settings()
    key = (api_key if api_key is not None else settings.get("jsearch_api_key", "")).strip()
    if not key:
        raise ValueError("No JSearch RapidAPI key configured. Add one in Sources & Settings.")

    q_list = [q.strip() for q in (queries if queries is not None else settings.get("jsearch_queries", [])) if q.strip()]
    if not q_list:
        raise ValueError("Add at least one JSearch query in Sources & Settings.")

    company_id = _ensure_jsearch_company_id()
    headers = {
        "X-RapidAPI-Key": key,
        "X-RapidAPI-Host": JSEARCH_HOST,
        "Accept": "application/json",
    }

    parsed_jobs: list[dict[str, Any]] = []
    errors: list[str] = []

    async with httpx.AsyncClient(timeout=20.0) as client:
        for q in q_list[:10]:
            search_q = q if "usa" in q.lower() or "united states" in q.lower() else f"{q} in USA"
            try:
                resp = await client.get(
                    JSEARCH_URL,
                    headers=headers,
                    params={
                        "query": search_q,
                        "page": "1",
                        "num_pages": "1",
                        "date_posted": date_posted,
                        "country": "us",
                    },
                )
                resp.raise_for_status()
                data = resp.json().get("data") or []
                for item in data:
                    p = parse_jsearch_item(item)
                    if p:
                        parsed_jobs.append(p)
            except Exception as exc:
                errors.append(f"{q}: {type(exc).__name__}: {str(exc)[:140]}")

    now = utc_now_iso()
    added = 0
    updated = 0
    seen_hashes: set[str] = set()

    with db_session() as conn:
        for j in parsed_jobs:
            h = make_dedup_hash(j["company_name"], j["title"], j["location"])
            if h in seen_hashes:
                continue
            seen_hashes.add(h)
            category = classify_role(j["title"], j.get("department", ""))
            exp_level, req_years = classify_experience_level(j["title"], j.get("description_text", ""))
            us_flag = 1 if is_us_location(j["location"], j["title"], j.get("description_text", "")) else 0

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
                        j["location"],
                        j["description_text"],
                        j["department"],
                        j["remote_type"],
                        j["posted_at"],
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
                        j["external_id"],
                        company_id,
                        j["company_name"],
                        j["title"],
                        j["location"],
                        j["remote_type"],
                        j["department"],
                        j["url"],
                        j["description_text"],
                        j["posted_at"],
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

        status = "ok" if not errors or seen_hashes else "error"
        err_str = "; ".join(errors)[:220] if errors else None
        total_jsearch_active = conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE company_id = ? AND is_active = 1", (company_id,)
        ).fetchone()[0]
        conn.execute(
            "UPDATE companies SET last_scraped_at = ?, last_status = ?, last_error = ?, job_count = ? WHERE id = ?",
            (now, status, err_str, total_jsearch_active, company_id),
        )

    from app.services.matcher import score_active_resume_against_all_jobs
    rescored = score_active_resume_against_all_jobs()

    discord_notified = 0
    try:
        from app.services.discord_notify import notify_new_matching_jobs
        discord_notified = await notify_new_matching_jobs()
    except Exception:
        discord_notified = 0

    return {
        "scraped_at": now,
        "queries_run": len(q_list[:10]),
        "jobs_fetched": len(parsed_jobs),
        "jobs_added": added,
        "jobs_updated": updated,
        "matches_scored": rescored,
        "discord_notified": discord_notified,
        "errors": errors,
    }
