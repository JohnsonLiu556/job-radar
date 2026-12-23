from __future__ import annotations

import json
from typing import Any

import httpx

from app.db import RELEVANT_WHITE_COLLAR_CATEGORIES, db_session, get_all_settings, utc_now_iso


def _embed_color(score: float | None) -> int:
    if score is None:
        return 0x38BDF8  # sky blue
    if score >= 70:
        return 0x34D399  # green
    if score >= 48:
        return 0xFBBF24  # amber
    return 0x94A3B8  # slate


def _exp_label(level: str, req_years: int | None) -> str:
    if level == "new_grad":
        return "New Grad / Entry"
    if level == "intern":
        return "Internship"
    if level == "entry_unspecified":
        return "0 yrs / Entry"
    if req_years and req_years >= 1:
        return f"{req_years}+ yrs"
    return "Mid / Senior"


def format_job_embed(job: dict[str, Any]) -> dict[str, Any]:
    """Build a Discord embed payload for a single job match."""
    score = job.get("match_score")
    score_str = f"{round(score)}%" if score is not None else "Unscored"
    matched = job.get("matched_skills") or []
    if isinstance(matched, str):
        try:
            matched = json.loads(matched)
        except json.JSONDecodeError:
            matched = []

    fields: list[dict[str, Any]] = [
        {"name": "Company", "value": str(job.get("company_name") or "Unknown")[:256], "inline": True},
        {"name": "Match Score", "value": score_str, "inline": True},
        {"name": "Level", "value": _exp_label(job.get("experience_level", ""), job.get("required_years")), "inline": True},
        {"name": "Location", "value": str(job.get("location") or "Location unlisted")[:256], "inline": True},
        {"name": "Role Type", "value": str(job.get("role_category") or "Other")[:128], "inline": True},
    ]
    if matched:
        fields.append({"name": "Matched Skills", "value": ", ".join(matched[:6])[:512], "inline": False})

    embed: dict[str, Any] = {
        "title": str(job.get("title") or "New Job Match")[:256],
        "url": str(job.get("url") or ""),
        "color": _embed_color(score),
        "fields": fields,
        "footer": {"text": "Job Radar"},
    }
    posted = job.get("posted_at") or job.get("first_seen_at")
    if posted:
        embed["description"] = f"Posted: `{str(posted)[:10]}`"
    return embed


async def send_discord_test(webhook_url: str) -> dict[str, Any]:
    """Send a verification embed to a Discord webhook URL."""
    url = (webhook_url or "").strip()
    if not url or not (url.startswith("https://discord.com/api/webhooks/") or url.startswith("https://discordapp.com/api/webhooks/")):
        raise ValueError("Invalid Discord webhook URL. It should start with https://discord.com/api/webhooks/")

    payload = {
        "username": "Job Radar",
        "content": "Connected! You will receive alerts here when fresh matching roles are scraped.",
        "embeds": [
            {
                "title": "Job Radar Discord Alerts Active",
                "color": 0x34D399,
                "description": "Automatic alerts are enabled for newly discovered jobs matching your filters.",
                "footer": {"text": "Job Radar"},
            }
        ],
    }
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(url, json=payload)
        if resp.status_code >= 400:
            raise RuntimeError(f"Discord returned HTTP {resp.status_code}: {resp.text[:200]}")
    return {"sent": True, "status_code": resp.status_code}


async def notify_new_matching_jobs(max_per_run: int = 20) -> int:
    """Send Discord webhook alerts for un-notified active jobs matching the user's configured filters."""
    settings = get_all_settings()
    webhook_url = (settings.get("discord_webhook_url") or "").strip()
    if not webhook_url:
        return 0

    min_score = float(settings.get("discord_min_score", 0) or 0)
    max_age_days = int(settings.get("max_job_age_days", 2))
    max_years = int(settings.get("max_required_years", 0))
    default_exp = settings.get("default_experience_filter", "entry")
    us_only = bool(settings.get("us_only", True))
    white_collar_only = bool(settings.get("white_collar_only", True))

    with db_session() as conn:
        resume_row = conn.execute(
            "SELECT id FROM resumes WHERE is_active = 1 ORDER BY id DESC LIMIT 1"
        ).fetchone()
        active_resume_id = resume_row["id"] if resume_row else None

        where = [
            "j.is_active = 1",
            "j.notified_at IS NULL",
            "(LENGTH(COALESCE(j.description_text, '')) >= 80 OR j.experience_level IN ('new_grad', 'intern'))",
        ]
        params: list[Any] = []

        if white_collar_only:
            placeholders = ",".join("?" for _ in RELEVANT_WHITE_COLLAR_CATEGORIES)
            where.append(f"j.role_category IN ({placeholders})")
            params.extend(RELEVANT_WHITE_COLLAR_CATEGORIES)

        for ekw in settings.get("excluded_keywords", []):
            kw_clean = (ekw or "").strip().lower()
            if kw_clean:
                where.append("LOWER(j.title) NOT LIKE ?")
                params.append(f"%{kw_clean}%")

        if us_only:
            where.append("j.is_us = 1")
        if max_age_days > 0:
            where.append("julianday(COALESCE(j.posted_at, j.first_seen_at)) >= julianday('now', '-' || ? || ' days')")
            params.append(max_age_days)

        if default_exp == "entry":
            where.append("j.experience_level IN ('new_grad', 'entry_unspecified')")
            where.append("(j.required_years IS NULL OR j.required_years <= ?)")
            params.append(max_years)
        elif default_exp == "new_grad":
            where.append("j.experience_level = 'new_grad'")
            where.append("(j.required_years IS NULL OR j.required_years <= ?)")
            params.append(max_years)
        elif default_exp == "entry_with_intern":
            where.append("j.experience_level IN ('new_grad', 'entry_unspecified', 'intern')")
            where.append("(j.required_years IS NULL OR j.required_years <= ?)")
            params.append(max_years)
        elif default_exp == "intern":
            where.append("j.experience_level = 'intern'")

        if active_resume_id:
            join_sql = "LEFT JOIN job_matches jm ON jm.job_id = j.id AND jm.resume_id = ?"
            query_params: list[Any] = [active_resume_id] + params
            if min_score > 0:
                where.append("COALESCE(jm.score, 0) >= ?")
                query_params.append(min_score)
            select_extra = """
                COALESCE(jm.score, NULL) AS match_score,
                COALESCE(jm.matched_skills_json, '[]') AS matched_skills
            """
        else:
            join_sql = ""
            query_params = list(params)
            select_extra = "NULL AS match_score, '[]' AS matched_skills"

        query_params.append(max_per_run)
        rows = conn.execute(
            f"""
            SELECT j.*, {select_extra}
            FROM jobs j
            {join_sql}
            WHERE {' AND '.join(where)}
            ORDER BY COALESCE(jm.score, 0) DESC, COALESCE(j.posted_at, j.first_seen_at) DESC
            LIMIT ?
            """,
            query_params,
        ).fetchall()

    jobs = [dict(r) for r in rows]
    if not jobs:
        return 0

    sent_ids: list[int] = []
    async with httpx.AsyncClient(timeout=15.0) as client:
        # Discord allows up to 10 embeds per webhook message
        for i in range(0, len(jobs), 10):
            batch = jobs[i:i + 10]
            embeds = [format_job_embed(j) for j in batch]
            payload = {
                "username": "Job Radar",
                "content": f"🎯 **{len(batch)} fresh matching role{'s' if len(batch) != 1 else ''}** found:" if i == 0 else "",
                "embeds": embeds,
            }
            resp = await client.post(webhook_url, json=payload)
            if resp.status_code < 400:
                sent_ids.extend([j["id"] for j in batch])

    if sent_ids:
        now = utc_now_iso()
        with db_session() as conn:
            placeholders = ",".join("?" for _ in sent_ids)
            conn.execute(
                f"UPDATE jobs SET notified_at = ? WHERE id IN ({placeholders})",
                (now, *sent_ids),
            )
    return len(sent_ids)
