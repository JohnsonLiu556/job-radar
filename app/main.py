from __future__ import annotations

import asyncio
import json
import re
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.db import (
    BASE_DIR,
    RELEVANT_WHITE_COLLAR_CATEGORIES,
    db_session,
    get_all_settings,
    init_db,
    set_settings,
    utc_now_iso,
)
from app.scrapers.jsearch import run_jsearch_scrape
from app.scrapers.manager import detect_company_source, scrape_all_companies
from app.scrapers.vc_importer import VC_BOARDS, import_vc_portfolio
from app.services.discord_notify import send_discord_test
from app.services.llm import call_llm_json, is_llm_configured
from app.services.matcher import score_active_resume_against_all_jobs
from app.services.resume_parser import (
    extract_text_and_hazards_docx,
    extract_text_and_hazards_pdf,
    parse_resume_and_audit,
)
from app.services.suggestions import suggest_adjacent_roles
from app.services.tailor import export_tailored_docx, generate_tailoring_report

STATIC_DIR = BASE_DIR / "static"
scheduler = AsyncIOScheduler()
scrape_lock = asyncio.Lock()


async def _scheduled_scrape_job() -> None:
    if not get_all_settings().get("auto_scrape_enabled", True):
        return
    if scrape_lock.locked():
        return
    async with scrape_lock:
        await scrape_all_companies()


def _reschedule_scraper(interval_minutes: int, enabled: bool = True) -> None:
    interval = max(5, min(int(interval_minutes), 1440))
    existing = scheduler.get_job("periodic_scrape")
    if not enabled:
        if existing:
            scheduler.pause_job("periodic_scrape")
        return
    if existing:
        scheduler.reschedule_job("periodic_scrape", trigger="interval", minutes=interval)
        scheduler.resume_job("periodic_scrape")
    else:
        scheduler.add_job(
            _scheduled_scrape_job,
            trigger="interval",
            minutes=interval,
            id="periodic_scrape",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )


def _next_scrape_iso() -> str | None:
    job = scheduler.get_job("periodic_scrape") if scheduler.running else None
    if job and job.next_run_time:
        return job.next_run_time.replace(microsecond=0).isoformat()
    return None


async def _scheduled_jsearch_job() -> None:
    s = get_all_settings()
    if not (s.get("jsearch_api_key") or "").strip():
        return
    if scrape_lock.locked():
        return
    async with scrape_lock:
        try:
            await run_jsearch_scrape()
        except Exception:
            pass


def _reschedule_jsearch(interval_hours: int) -> None:
    hours = max(1, min(int(interval_hours), 72))
    if scheduler.get_job("periodic_jsearch"):
        scheduler.reschedule_job("periodic_jsearch", trigger="interval", hours=hours)
    else:
        scheduler.add_job(
            _scheduled_jsearch_job,
            trigger="interval",
            hours=hours,
            id="periodic_jsearch",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    settings = get_all_settings()
    _reschedule_scraper(
        settings.get("scrape_interval_minutes", 15),
        enabled=bool(settings.get("auto_scrape_enabled", True)),
    )
    _reschedule_jsearch(settings.get("jsearch_interval_hours", 12))
    if not scheduler.running:
        scheduler.start()
    yield
    if scheduler.running:
        scheduler.shutdown(wait=False)


app = FastAPI(title="Job Radar API", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# Pydantic Models
# ---------------------------------------------------------------------------

class CompanyCreate(BaseModel):
    name: str | None = None
    url_or_slug: str = Field(..., min_length=2)
    ats_type: str | None = None
    industry: str = "Other"


class CompanyUpdate(BaseModel):
    name: str | None = None
    enabled: bool | None = None


class JobStatusUpdate(BaseModel):
    status: str = Field(..., pattern="^(new|saved|applied|dismissed)$")


class ResumeTextInput(BaseModel):
    filename: str = "pasted_resume.txt"
    text: str = Field(..., min_length=30)


class TailorRequest(BaseModel):
    job_id: int | None = None
    custom_jd_title: str | None = None
    custom_jd_text: str | None = None
    company_name: str | None = None


class ExportDocxRequest(BaseModel):
    accepted_summary: str | None = None
    accepted_bullets: list[dict[str, str]] | None = None


class SettingsUpdate(BaseModel):
    scrape_interval_minutes: int | None = Field(default=None, ge=5, le=1440)
    auto_scrape_enabled: bool | None = None
    role_keywords: list[str] | None = None
    excluded_keywords: list[str] | None = None
    filter_to_target_roles: bool | None = None
    max_required_years: int | None = Field(default=None, ge=0, le=15)
    default_experience_filter: str | None = Field(
        default=None, pattern="^(entry|new_grad|entry_with_intern|intern|all)$"
    )
    us_only: bool | None = None
    max_job_age_days: int | None = Field(default=None, ge=0, le=365)
    discord_webhook_url: str | None = None
    discord_min_score: int | None = Field(default=None, ge=0, le=100)
    jsearch_api_key: str | None = None
    jsearch_interval_hours: int | None = Field(default=None, ge=1, le=72)
    jsearch_queries: list[str] | None = None
    llm_provider: str | None = Field(default=None, pattern="^(none|gemini|openai)$")
    llm_api_key: str | None = None
    llm_model: str | None = None


class AutoScrapeToggle(BaseModel):
    enabled: bool


class DiscordTestRequest(BaseModel):
    webhook_url: str | None = None


class VCImportRequest(BaseModel):
    vc_url: str = Field(..., min_length=8)
    vc_name: str = ""
    stages: list[str] | None = None
    max_companies: int = Field(default=25, ge=1, le=100)
    scrape_after: bool = True


class AddKeywordsRequest(BaseModel):
    keywords: list[str] = Field(..., min_length=1)


# ---------------------------------------------------------------------------
# Health & Stats
# ---------------------------------------------------------------------------

@app.get("/api/health")
async def health() -> dict[str, Any]:
    return {"status": "ok", "timestamp": utc_now_iso(), "llm_configured": is_llm_configured()}


@app.get("/api/stats")
async def stats() -> dict[str, Any]:
    settings = get_all_settings()
    max_years = int(settings.get("max_required_years", 0))
    default_exp = settings.get("default_experience_filter", "entry")
    us_only = bool(settings.get("us_only", True))
    max_age_days = int(settings.get("max_job_age_days", 2))
    us_clause = "AND is_us = 1" if us_only else ""
    us_join_clause = "AND j.is_us = 1" if us_only else ""
    age_params: tuple[Any, ...] = (max_age_days,) if max_age_days > 0 else ()
    age_clause = "AND julianday(COALESCE(posted_at, first_seen_at)) >= julianday('now', '-' || ? || ' days')" if max_age_days > 0 else ""
    age_join_clause = "AND julianday(COALESCE(j.posted_at, j.first_seen_at)) >= julianday('now', '-' || ? || ' days')" if max_age_days > 0 else ""

    excluded_kws = [k.strip().lower() for k in settings.get("excluded_keywords", []) if k.strip()]
    excl_clause = " ".join("AND LOWER(title) NOT LIKE ?" for _ in excluded_kws)
    excl_join_clause = " ".join("AND LOWER(j.title) NOT LIKE ?" for _ in excluded_kws)
    excl_params: tuple[Any, ...] = tuple(f"%{k}%" for k in excluded_kws)

    white_collar_only = bool(settings.get("white_collar_only", True))
    wc_placeholders = ",".join("?" for _ in RELEVANT_WHITE_COLLAR_CATEGORIES)
    wc_clause = f"AND role_category IN ({wc_placeholders})" if white_collar_only else ""
    wc_join_clause = f"AND j.role_category IN ({wc_placeholders})" if white_collar_only else ""
    wc_params: tuple[Any, ...] = RELEVANT_WHITE_COLLAR_CATEGORIES if white_collar_only else ()

    with db_session() as conn:
        active_jobs = conn.execute(f"SELECT COUNT(*) FROM jobs WHERE is_active = 1 {us_clause} {excl_clause} {wc_clause}", (*excl_params, *wc_params)).fetchone()[0]
        entry_level_jobs = conn.execute(
            f"""
            SELECT COUNT(*) FROM jobs
            WHERE is_active = 1 {us_clause} {age_clause} {excl_clause} {wc_clause}
              AND experience_level IN ('new_grad', 'entry_unspecified')
              AND (required_years IS NULL OR required_years <= ?)
            """,
            (*age_params, *excl_params, *wc_params, max_years),
        ).fetchone()[0]
        new_grad_jobs = conn.execute(
            f"""
            SELECT COUNT(*) FROM jobs
            WHERE is_active = 1 {us_clause} {age_clause} {excl_clause} {wc_clause}
              AND experience_level = 'new_grad'
              AND (required_years IS NULL OR required_years <= ?)
            """,
            (*age_params, *excl_params, *wc_params, max_years),
        ).fetchone()[0]
        intern_jobs = conn.execute(
            f"SELECT COUNT(*) FROM jobs WHERE is_active = 1 {us_clause} {age_clause} {excl_clause} {wc_clause} AND experience_level = 'intern'",
            (*age_params, *excl_params, *wc_params),
        ).fetchone()[0]
        companies_total = conn.execute("SELECT COUNT(*) FROM companies").fetchone()[0]
        companies_enabled = conn.execute("SELECT COUNT(*) FROM companies WHERE enabled = 1").fetchone()[0]
        last_scraped_row = conn.execute("SELECT MAX(last_scraped_at) FROM companies").fetchone()
        resume_row = conn.execute(
            "SELECT id, filename, uploaded_at, ats_audit_json FROM resumes WHERE is_active = 1 ORDER BY id DESC LIMIT 1"
        ).fetchone()
        top_matches = 0
        saved_count = 0
        applied_count = 0
        if resume_row:
            rid = resume_row["id"]
            if default_exp == "all":
                exp_clause = ""
                top_params: tuple[Any, ...] = (rid, *age_params, *excl_params, *wc_params)
            else:
                exp_clause = "AND j.experience_level IN ('new_grad', 'entry_unspecified') AND (j.required_years IS NULL OR j.required_years <= ?)"
                top_params = (rid, *age_params, *excl_params, *wc_params, max_years)
            top_matches = conn.execute(
                f"""
                SELECT COUNT(*) FROM job_matches jm
                JOIN jobs j ON j.id = jm.job_id
                WHERE jm.resume_id = ? AND j.is_active = 1 {us_join_clause} {age_join_clause} {excl_join_clause} {wc_join_clause} AND jm.score >= 70 AND jm.status != 'dismissed'
                {exp_clause}
                """,
                top_params,
            ).fetchone()[0]
            saved_count = conn.execute(
                "SELECT COUNT(*) FROM job_matches WHERE resume_id = ? AND status = 'saved'", (rid,)
            ).fetchone()[0]
            applied_count = conn.execute(
                "SELECT COUNT(*) FROM job_matches WHERE resume_id = ? AND status = 'applied'", (rid,)
            ).fetchone()[0]

    resume_summary = None
    if resume_row:
        audit = json.loads(resume_row["ats_audit_json"])
        resume_summary = {
            "id": resume_row["id"],
            "filename": resume_row["filename"],
            "uploaded_at": resume_row["uploaded_at"],
            "ats_readiness_score": audit.get("ats_readiness_score", 0),
        }

    return {
        "active_jobs": active_jobs,
        "entry_level_jobs": entry_level_jobs,
        "new_grad_jobs": new_grad_jobs,
        "intern_jobs": intern_jobs,
        "us_only": us_only,
        "max_job_age_days": max_age_days,
        "discord_configured": bool((settings.get("discord_webhook_url") or "").strip()),
        "companies_total": companies_total,
        "companies_enabled": companies_enabled,
        "last_scraped_at": last_scraped_row[0] if last_scraped_row else None,
        "scrape_interval_minutes": settings["scrape_interval_minutes"],
        "auto_scrape_enabled": settings["auto_scrape_enabled"],
        "next_scrape_at": _next_scrape_iso() if settings["auto_scrape_enabled"] else None,
        "max_required_years": max_years,
        "default_experience_filter": default_exp,
        "is_scraping": scrape_lock.locked(),
        "top_matches": top_matches,
        "saved_count": saved_count,
        "applied_count": applied_count,
        "active_resume": resume_summary,
        "llm_configured": is_llm_configured(),
        "llm_provider": settings.get("llm_provider", "none"),
    }


# ---------------------------------------------------------------------------
# Companies & Scraping
# ---------------------------------------------------------------------------

@app.get("/api/companies")
async def list_companies() -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute("SELECT * FROM companies ORDER BY enabled DESC, name ASC").fetchall()
    return [dict(r) for r in rows]


@app.post("/api/companies")
async def add_company(payload: CompanyCreate) -> dict[str, Any]:
    ats_type, slug_or_url, guessed_name = await detect_company_source(payload.url_or_slug, payload.ats_type)
    name = (payload.name or guessed_name).strip()
    industry = (payload.industry or "Other").strip() or "Other"

    with db_session() as conn:
        existing = conn.execute(
            "SELECT * FROM companies WHERE LOWER(slug_or_url) = LOWER(?)", (slug_or_url,)
        ).fetchone()
        if existing:
            return {**dict(existing), "already_exists": True}
        cur = conn.execute(
            "INSERT INTO companies (name, ats_type, slug_or_url, industry, enabled) VALUES (?, ?, ?, ?, 1)",
            (name, ats_type, slug_or_url, industry),
        )
        new_id = cur.lastrowid
        row = conn.execute("SELECT * FROM companies WHERE id = ?", (new_id,)).fetchone()
    return dict(row)


@app.patch("/api/companies/{company_id}")
async def update_company(company_id: int, payload: CompanyUpdate) -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute("SELECT * FROM companies WHERE id = ?", (company_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Company not found")
        name = payload.name.strip() if payload.name is not None else row["name"]
        enabled = (1 if payload.enabled else 0) if payload.enabled is not None else row["enabled"]
        conn.execute("UPDATE companies SET name = ?, enabled = ? WHERE id = ?", (name, enabled, company_id))
        updated = conn.execute("SELECT * FROM companies WHERE id = ?", (company_id,)).fetchone()
    return dict(updated)


@app.delete("/api/companies/{company_id}")
async def delete_company(company_id: int) -> dict[str, Any]:
    with db_session() as conn:
        cur = conn.execute("DELETE FROM companies WHERE id = ?", (company_id,))
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Company not found")
    return {"deleted": True, "id": company_id}


@app.post("/api/scrape")
async def trigger_scrape(company_id: int | None = Query(default=None)) -> dict[str, Any]:
    if scrape_lock.locked():
        raise HTTPException(status_code=409, detail="A scrape is already in progress. Please wait.")
    async with scrape_lock:
        result = await scrape_all_companies([company_id] if company_id else None)
    return result


@app.post("/api/auto-scrape")
async def toggle_auto_scrape(payload: AutoScrapeToggle) -> dict[str, Any]:
    set_settings({"auto_scrape_enabled": payload.enabled})
    s = get_all_settings()
    if scheduler.running:
        _reschedule_scraper(s["scrape_interval_minutes"], enabled=payload.enabled)
    return {
        "auto_scrape_enabled": payload.enabled,
        "scrape_interval_minutes": s["scrape_interval_minutes"],
        "next_scrape_at": _next_scrape_iso() if payload.enabled else None,
    }


@app.post("/api/jsearch/run")
async def trigger_jsearch() -> dict[str, Any]:
    if scrape_lock.locked():
        raise HTTPException(status_code=409, detail="A scrape is already in progress. Please wait.")
    async with scrape_lock:
        try:
            return await run_jsearch_scrape()
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc))


@app.get("/api/vc/boards")
async def list_vc_boards() -> list[dict[str, str]]:
    return VC_BOARDS


@app.post("/api/vc/import")
async def run_vc_import(payload: VCImportRequest) -> dict[str, Any]:
    try:
        result = await import_vc_portfolio(
            vc_url=payload.vc_url,
            vc_name=payload.vc_name,
            stages=payload.stages,
            max_companies=payload.max_companies,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Could not import VC board: {exc}")

    scrape_summary = None
    if payload.scrape_after and result["added_ids"] and not scrape_lock.locked():
        async with scrape_lock:
            scrape_summary = await scrape_all_companies(result["added_ids"])
    return {**result, "scrape": scrape_summary}


# ---------------------------------------------------------------------------
# Jobs & Matches
# ---------------------------------------------------------------------------

@app.get("/api/jobs")
async def list_jobs(
    q: str = "",
    role_category: str = "",
    industry: str = "",
    funding_stage: str = "",
    remote_only: bool = False,
    us_only: bool = True,
    max_age_days: int | None = None,
    min_score: float = 0,
    status: str = "",
    company_id: int | None = None,
    experience_level: str = "entry",
    max_years: int | None = None,
    sort: str = "score",
    limit: int = Query(default=150, le=500),
) -> dict[str, Any]:
    settings = get_all_settings()
    effective_max_years = int(settings.get("max_required_years", 0)) if max_years is None else int(max_years)
    effective_max_age = int(settings.get("max_job_age_days", 2)) if max_age_days is None else int(max_age_days)

    with db_session() as conn:
        resume_row = conn.execute(
            "SELECT id FROM resumes WHERE is_active = 1 ORDER BY id DESC LIMIT 1"
        ).fetchone()
        active_resume_id = resume_row["id"] if resume_row else None

        params: list[Any] = []
        where = ["j.is_active = 1"]
        if us_only:
            where.append("j.is_us = 1")
        if effective_max_age > 0:
            where.append("julianday(COALESCE(j.posted_at, j.first_seen_at)) >= julianday('now', '-' || ? || ' days')")
            params.append(effective_max_age)
        for ekw in settings.get("excluded_keywords", []):
            kw_clean = (ekw or "").strip().lower()
            if kw_clean:
                where.append("LOWER(j.title) NOT LIKE ?")
                params.append(f"%{kw_clean}%")

        if experience_level == "entry":
            where.append("j.experience_level IN ('new_grad', 'entry_unspecified')")
            where.append("(j.required_years IS NULL OR j.required_years <= ?)")
            params.append(effective_max_years)
        elif experience_level == "new_grad":
            where.append("j.experience_level = 'new_grad'")
            where.append("(j.required_years IS NULL OR j.required_years <= ?)")
            params.append(effective_max_years)
        elif experience_level == "entry_with_intern":
            where.append("j.experience_level IN ('new_grad', 'entry_unspecified', 'intern')")
            where.append("(j.required_years IS NULL OR j.required_years <= ?)")
            params.append(effective_max_years)
        elif experience_level == "intern":
            where.append("j.experience_level = 'intern'")
        # else "all": no experience filter

        if q.strip():
            like = f"%{q.strip()}%"
            where.append("(j.title LIKE ? OR j.company_name LIKE ? OR j.location LIKE ? OR j.description_text LIKE ?)")
            params.extend([like, like, like, like])
        if role_category and role_category != "all":
            where.append("j.role_category = ?")
            params.append(role_category)
        elif settings.get("white_collar_only", True):
            wc_ph = ",".join("?" for _ in RELEVANT_WHITE_COLLAR_CATEGORIES)
            where.append(f"j.role_category IN ({wc_ph})")
            params.extend(RELEVANT_WHITE_COLLAR_CATEGORIES)
        if industry and industry != "all":
            where.append("c.industry = ?")
            params.append(industry)
        if funding_stage and funding_stage != "all":
            where.append("c.funding_stage = ?")
            params.append(funding_stage)
        if remote_only:
            where.append("j.remote_type = 'remote'")
        if company_id:
            where.append("j.company_id = ?")
            params.append(company_id)

        if active_resume_id:
            join_sql = "LEFT JOIN job_matches jm ON jm.job_id = j.id AND jm.resume_id = ?"
            params_with_join: list[Any] = [active_resume_id] + params
            if min_score > 0:
                where.append("COALESCE(jm.score, 0) >= ?")
                params_with_join.append(min_score)
            if status and status != "all":
                where.append("COALESCE(jm.status, 'new') = ?")
                params_with_join.append(status)
            else:
                where.append("COALESCE(jm.status, 'new') != 'dismissed'")
            order_sql = {
                "score": "COALESCE(jm.score, 0) DESC, j.first_seen_at DESC",
                "newest": "COALESCE(j.posted_at, j.first_seen_at) DESC, COALESCE(jm.score, 0) DESC",
                "company": "j.company_name ASC, COALESCE(jm.score, 0) DESC",
            }.get(sort, "COALESCE(jm.score, 0) DESC")
            select_extra = """
                COALESCE(jm.score, NULL) AS match_score,
                COALESCE(jm.matched_skills_json, '[]') AS matched_skills_json,
                COALESCE(jm.missing_skills_json, '[]') AS missing_skills_json,
                COALESCE(jm.reasoning, '') AS reasoning,
                COALESCE(jm.status, 'new') AS status
            """
            final_params = params_with_join + [limit]
        else:
            join_sql = ""
            select_extra = """
                NULL AS match_score,
                '[]' AS matched_skills_json,
                '[]' AS missing_skills_json,
                '' AS reasoning,
                'new' AS status
            """
            order_sql = {
                "newest": "COALESCE(j.posted_at, j.first_seen_at) DESC",
                "company": "j.company_name ASC",
            }.get(sort, "j.first_seen_at DESC")
            final_params = params + [limit]

        sql = f"""
            SELECT j.*, c.industry AS industry, c.funding_stage AS funding_stage, c.vc_firm AS vc_firm, {select_extra}
            FROM jobs j
            JOIN companies c ON c.id = j.company_id
            {join_sql}
            WHERE {' AND '.join(where)}
            ORDER BY {order_sql}
            LIMIT ?
        """
        rows = conn.execute(sql, final_params).fetchall()

    items: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        d["matched_skills"] = json.loads(d.pop("matched_skills_json", "[]"))
        d["missing_skills"] = json.loads(d.pop("missing_skills_json", "[]"))
        items.append(d)

    return {"has_resume": active_resume_id is not None, "count": len(items), "jobs": items}


@app.patch("/api/jobs/{job_id}/status")
async def update_job_status(job_id: int, payload: JobStatusUpdate) -> dict[str, Any]:
    with db_session() as conn:
        job = conn.execute("SELECT id FROM jobs WHERE id = ?", (job_id,)).fetchone()
        if not job:
            raise HTTPException(status_code=404, detail="Job not found")
        resume = conn.execute(
            "SELECT id FROM resumes WHERE is_active = 1 ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if not resume:
            raise HTTPException(status_code=400, detail="Upload a resume first to track match statuses.")
        now = utc_now_iso()
        conn.execute(
            """
            INSERT INTO job_matches (job_id, resume_id, score, matched_skills_json, missing_skills_json, reasoning, status, updated_at)
            VALUES (?, ?, 0, '[]', '[]', '', ?, ?)
            ON CONFLICT(job_id, resume_id) DO UPDATE SET status = excluded.status, updated_at = excluded.updated_at
            """,
            (job_id, resume["id"], payload.status, now),
        )
    return {"job_id": job_id, "status": payload.status}


@app.post("/api/jobs/rerank")
async def rerank_top_jobs(top_n: int = Query(default=15, ge=1, le=30)) -> dict[str, Any]:
    if not is_llm_configured():
        raise HTTPException(status_code=400, detail="Configure a Gemini or OpenAI API key in Settings to use LLM reranking.")
    with db_session() as conn:
        resume = conn.execute("SELECT * FROM resumes WHERE is_active = 1 ORDER BY id DESC LIMIT 1").fetchone()
        if not resume:
            raise HTTPException(status_code=400, detail="Upload a resume first.")
        rows = conn.execute(
            """
            SELECT j.id, j.title, j.company_name, j.location, j.description_text, jm.score
            FROM jobs j
            JOIN job_matches jm ON jm.job_id = j.id AND jm.resume_id = ?
            WHERE j.is_active = 1 AND jm.status != 'dismissed'
            ORDER BY jm.score DESC
            LIMIT ?
            """,
            (resume["id"], top_n),
        ).fetchall()

    jobs_payload = [
        {"job_id": r["id"], "title": r["title"], "company": r["company_name"], "snippet": (r["description_text"] or "")[:700]}
        for r in rows
    ]
    prompt = f"""Score how well this candidate's resume fits each job (0-100) for PM/Project/Program/Analyst roles.
CANDIDATE RESUME:
{resume['raw_text'][:3000]}

JOBS:
{json.dumps(jobs_payload)}

Return JSON: {{"scores": [{{"job_id": 123, "score": 85, "reasoning": "1 concise sentence"}}]}}"""
    res = await call_llm_json(prompt, system_prompt="Return valid JSON only.")
    if not res or not isinstance(res.get("scores"), list):
        raise HTTPException(status_code=502, detail="LLM reranking failed or returned invalid JSON.")

    updated = 0
    now = utc_now_iso()
    with db_session() as conn:
        for item in res["scores"]:
            if not isinstance(item, dict):
                continue
            jid = item.get("job_id")
            sc = item.get("score")
            if jid is None or sc is None:
                continue
            conn.execute(
                "UPDATE job_matches SET score = ?, reasoning = ?, updated_at = ? WHERE job_id = ? AND resume_id = ?",
                (max(0.0, min(100.0, float(sc))), str(item.get("reasoning", ""))[:400], now, int(jid), resume["id"]),
            )
            updated += 1
    return {"reranked": updated}


# ---------------------------------------------------------------------------
# Resume Upload, Parsing & ATS Audit
# ---------------------------------------------------------------------------

def _save_active_resume(filename: str, raw_text: str, hazards: dict[str, Any] | None = None) -> dict[str, Any]:
    parsed, audit = parse_resume_and_audit(raw_text, hazards)
    now = utc_now_iso()
    with db_session() as conn:
        conn.execute("UPDATE resumes SET is_active = 0")
        cur = conn.execute(
            """
            INSERT INTO resumes (filename, raw_text, parsed_json, ats_audit_json, uploaded_at, is_active)
            VALUES (?, ?, ?, ?, ?, 1)
            """,
            (filename, raw_text, json.dumps(parsed), json.dumps(audit), now),
        )
        rid = cur.lastrowid
    rescored = score_active_resume_against_all_jobs()
    return {
        "id": rid,
        "filename": filename,
        "uploaded_at": now,
        "parsed": parsed,
        "ats_audit": audit,
        "raw_text": raw_text,
        "jobs_rescored": rescored,
    }


@app.get("/api/resume")
async def get_active_resume() -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute(
            "SELECT * FROM resumes WHERE is_active = 1 ORDER BY id DESC LIMIT 1"
        ).fetchone()
    if not row:
        return {"resume": None}
    return {
        "resume": {
            "id": row["id"],
            "filename": row["filename"],
            "uploaded_at": row["uploaded_at"],
            "raw_text": row["raw_text"],
            "parsed": json.loads(row["parsed_json"]),
            "ats_audit": json.loads(row["ats_audit_json"]),
        }
    }


@app.post("/api/resume/upload")
async def upload_resume(file: UploadFile = File(...)) -> dict[str, Any]:
    filename = file.filename or "resume"
    ext = Path(filename).suffix.lower()
    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File too large (max 10MB).")

    try:
        if ext == ".pdf":
            raw_text, hazards = extract_text_and_hazards_pdf(data)
        elif ext in (".docx",):
            raw_text, hazards = extract_text_and_hazards_docx(data)
        elif ext in (".txt", ".md"):
            raw_text = data.decode("utf-8", errors="ignore").strip()
            hazards = None
        else:
            raise HTTPException(status_code=400, detail="Unsupported file type. Upload a .pdf, .docx, or .txt file.")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not parse resume file: {exc}")

    if len(raw_text.strip()) < 30:
        raise HTTPException(status_code=400, detail="Extracted text is too short. If this is a scanned image PDF, export a text-based PDF or DOCX.")

    return _save_active_resume(filename, raw_text, hazards)


@app.post("/api/resume/text")
async def upload_resume_text(payload: ResumeTextInput) -> dict[str, Any]:
    return _save_active_resume(payload.filename, payload.text.strip(), None)


@app.get("/api/resume/suggestions")
async def get_resume_suggestions() -> dict[str, Any]:
    with db_session() as conn:
        row = conn.execute(
            "SELECT raw_text, parsed_json FROM resumes WHERE is_active = 1 ORDER BY id DESC LIMIT 1"
        ).fetchone()
    if not row:
        return {"suggestions": []}
    settings = get_all_settings()
    suggestions = suggest_adjacent_roles(
        raw_text=row["raw_text"],
        parsed=json.loads(row["parsed_json"]),
        current_keywords=settings.get("role_keywords", []),
    )
    return {"suggestions": suggestions}


# ---------------------------------------------------------------------------
# ATS Tailor Studio & Export
# ---------------------------------------------------------------------------

@app.post("/api/tailor")
async def tailor_resume(payload: TailorRequest) -> dict[str, Any]:
    with db_session() as conn:
        resume_row = conn.execute(
            "SELECT * FROM resumes WHERE is_active = 1 ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if not resume_row:
            raise HTTPException(status_code=400, detail="Upload your resume first before tailoring.")

        jd_title = (payload.custom_jd_title or "").strip()
        jd_text = (payload.custom_jd_text or "").strip()
        company_name = (payload.company_name or "").strip()
        job_id = payload.job_id

        if job_id:
            job_row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if not job_row:
                raise HTTPException(status_code=404, detail="Job not found.")
            jd_title = jd_title or job_row["title"]
            jd_text = jd_text or job_row["description_text"]
            company_name = company_name or job_row["company_name"]

    if not jd_text or len(jd_text) < 25:
        raise HTTPException(status_code=400, detail="Provide a valid job selection or paste a job description (at least 25 characters).")

    resume_parsed = json.loads(resume_row["parsed_json"])
    report = await generate_tailoring_report(
        resume_raw=resume_row["raw_text"],
        resume_parsed=resume_parsed,
        jd_title=jd_title or "Target Role",
        jd_text=jd_text,
        company_name=company_name,
    )

    now = utc_now_iso()
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO tailoring_reports (job_id, resume_id, custom_jd_title, custom_jd_text, report_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (job_id, resume_row["id"], jd_title, jd_text, json.dumps(report), now),
        )
        report_id = cur.lastrowid

    return {"id": report_id, "job_id": job_id, "created_at": now, "report": report}


@app.get("/api/tailor/history")
async def tailor_history(limit: int = 20) -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT id, job_id, custom_jd_title, report_json, created_at FROM tailoring_reports ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        rep = json.loads(r["report_json"])
        out.append({
            "id": r["id"],
            "job_id": r["job_id"],
            "target_title": rep.get("target_title") or r["custom_jd_title"],
            "company_name": rep.get("company_name", ""),
            "current_keyword_score": rep.get("current_keyword_score", 0),
            "projected_keyword_score": rep.get("projected_keyword_score", 0),
            "created_at": r["created_at"],
            "report": rep,
        })
    return out


@app.post("/api/tailor/{report_id}/export-docx")
async def export_tailor_docx(report_id: int, payload: ExportDocxRequest | None = None) -> Response:
    with db_session() as conn:
        tr = conn.execute("SELECT * FROM tailoring_reports WHERE id = ?", (report_id,)).fetchone()
        if not tr:
            raise HTTPException(status_code=404, detail="Tailoring report not found.")
        res = conn.execute("SELECT * FROM resumes WHERE id = ?", (tr["resume_id"],)).fetchone()
        if not res:
            raise HTTPException(status_code=404, detail="Associated resume not found.")

    resume_parsed = json.loads(res["parsed_json"])
    report = json.loads(tr["report_json"])
    docx_bytes = export_tailored_docx(
        resume_parsed=resume_parsed,
        report=report,
        accepted_summary=payload.accepted_summary if payload else None,
        accepted_bullets=payload.accepted_bullets if payload else None,
    )
    safe_title = re.sub(r"[^a-zA-Z0-9]+", "_", report.get("target_title") or "tailored_resume").strip("_")[:40]
    filename = f"Resume_{safe_title}.docx"
    return Response(
        content=docx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

def _mask_key(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return "****"
    return f"{key[:4]}...{key[-4:]}"


@app.get("/api/settings")
async def read_settings() -> dict[str, Any]:
    s = get_all_settings()
    webhook = s.get("discord_webhook_url", "")
    jsearch_key = s.get("jsearch_api_key", "")
    return {
        "scrape_interval_minutes": s["scrape_interval_minutes"],
        "auto_scrape_enabled": s["auto_scrape_enabled"],
        "next_scrape_at": _next_scrape_iso() if s["auto_scrape_enabled"] else None,
        "role_keywords": s["role_keywords"],
        "excluded_keywords": s["excluded_keywords"],
        "filter_to_target_roles": s["filter_to_target_roles"],
        "max_required_years": s["max_required_years"],
        "default_experience_filter": s["default_experience_filter"],
        "us_only": s["us_only"],
        "max_job_age_days": s["max_job_age_days"],
        "discord_webhook_masked": _mask_key(webhook),
        "has_discord_webhook": bool(webhook),
        "discord_min_score": s["discord_min_score"],
        "jsearch_api_key_masked": _mask_key(jsearch_key),
        "has_jsearch_api_key": bool(jsearch_key),
        "jsearch_interval_hours": s["jsearch_interval_hours"],
        "jsearch_queries": s["jsearch_queries"],
        "llm_provider": s["llm_provider"],
        "llm_api_key_masked": _mask_key(s.get("llm_api_key", "")),
        "has_llm_api_key": bool(s.get("llm_api_key")),
        "llm_model": s["llm_model"],
    }


@app.put("/api/settings")
async def update_settings(payload: SettingsUpdate) -> dict[str, Any]:
    updates: dict[str, Any] = {}
    rescore_needed = False
    if payload.scrape_interval_minutes is not None:
        updates["scrape_interval_minutes"] = payload.scrape_interval_minutes
    if payload.auto_scrape_enabled is not None:
        updates["auto_scrape_enabled"] = payload.auto_scrape_enabled
    if (payload.scrape_interval_minutes is not None or payload.auto_scrape_enabled is not None) and scheduler.running:
        cur_s = get_all_settings()
        new_interval = payload.scrape_interval_minutes if payload.scrape_interval_minutes is not None else cur_s["scrape_interval_minutes"]
        new_enabled = payload.auto_scrape_enabled if payload.auto_scrape_enabled is not None else cur_s["auto_scrape_enabled"]
        _reschedule_scraper(new_interval, enabled=new_enabled)
    if payload.role_keywords is not None:
        cleaned = [k.strip() for k in payload.role_keywords if k.strip()]
        updates["role_keywords"] = cleaned
    if payload.excluded_keywords is not None:
        cleaned_excl = [k.strip().lower() for k in payload.excluded_keywords if k.strip()]
        updates["excluded_keywords"] = cleaned_excl
    if payload.filter_to_target_roles is not None:
        updates["filter_to_target_roles"] = payload.filter_to_target_roles
    if payload.max_required_years is not None:
        updates["max_required_years"] = payload.max_required_years
        rescore_needed = True
    if payload.default_experience_filter is not None:
        updates["default_experience_filter"] = payload.default_experience_filter
    if payload.us_only is not None:
        updates["us_only"] = payload.us_only
    if payload.max_job_age_days is not None:
        updates["max_job_age_days"] = payload.max_job_age_days
    if payload.discord_webhook_url is not None:
        if "..." not in payload.discord_webhook_url and payload.discord_webhook_url != "****":
            updates["discord_webhook_url"] = payload.discord_webhook_url.strip()
    if payload.discord_min_score is not None:
        updates["discord_min_score"] = payload.discord_min_score
    if payload.jsearch_api_key is not None:
        if "..." not in payload.jsearch_api_key and payload.jsearch_api_key != "****":
            updates["jsearch_api_key"] = payload.jsearch_api_key.strip()
    if payload.jsearch_interval_hours is not None:
        updates["jsearch_interval_hours"] = payload.jsearch_interval_hours
        if scheduler.running:
            _reschedule_jsearch(payload.jsearch_interval_hours)
    if payload.jsearch_queries is not None:
        updates["jsearch_queries"] = [q.strip() for q in payload.jsearch_queries if q.strip()]
    if payload.llm_provider is not None:
        updates["llm_provider"] = payload.llm_provider
    if payload.llm_api_key is not None:
        # Allow clearing with empty string or setting new key (ignore masked placeholder)
        if "..." not in payload.llm_api_key and payload.llm_api_key != "****":
            updates["llm_api_key"] = payload.llm_api_key.strip()
    if payload.llm_model is not None:
        updates["llm_model"] = payload.llm_model.strip()

    if updates:
        set_settings(updates)
    if rescore_needed:
        score_active_resume_against_all_jobs()
    return await read_settings()


@app.post("/api/discord/test")
async def test_discord_webhook(payload: DiscordTestRequest | None = None) -> dict[str, Any]:
    raw_url = (payload.webhook_url if payload and payload.webhook_url else "").strip()
    if not raw_url:
        raw_url = (get_all_settings().get("discord_webhook_url") or "").strip()
    if not raw_url:
        raise HTTPException(status_code=400, detail="Paste a Discord webhook URL first (or save one in Settings).")
    try:
        return await send_discord_test(raw_url)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@app.post("/api/settings/keywords/add")
async def add_role_keywords(payload: AddKeywordsRequest) -> dict[str, Any]:
    s = get_all_settings()
    current = list(s.get("role_keywords", []))
    existing_lower = {k.strip().lower() for k in current}
    added: list[str] = []
    for kw in payload.keywords:
        clean = kw.strip().lower()
        if clean and clean not in existing_lower:
            current.append(clean)
            existing_lower.add(clean)
            added.append(clean)
    if added:
        set_settings({"role_keywords": current})
    return {"added": added, "role_keywords": current}


# ---------------------------------------------------------------------------
# Static Frontend SPA
# ---------------------------------------------------------------------------

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
async def serve_index() -> FileResponse:
    index_file = STATIC_DIR / "index.html"
    if not index_file.exists():
        raise HTTPException(status_code=404, detail="Frontend not built yet.")
    return FileResponse(str(index_file))
