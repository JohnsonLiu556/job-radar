from __future__ import annotations

import json
import math
import re
from collections import Counter
from typing import Any

from app.db import db_session, get_all_settings, utc_now_iso
from app.services.skills import extract_skills, extract_years_experience, tokenize


def _cosine_tfidf(tokens_a: list[str], tokens_b: list[str], idf: dict[str, float]) -> float:
    if not tokens_a or not tokens_b:
        return 0.0
    ca = Counter(tokens_a)
    cb = Counter(tokens_b)
    common = set(ca.keys()) & set(cb.keys())
    if not common:
        return 0.0
    dot = sum((ca[t] * idf.get(t, 1.0)) * (cb[t] * idf.get(t, 1.0)) for t in common)
    norm_a = math.sqrt(sum((v * idf.get(t, 1.0)) ** 2 for t, v in ca.items()))
    norm_b = math.sqrt(sum((v * idf.get(t, 1.0)) ** 2 for t, v in cb.items()))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def _compute_idf(docs: list[list[str]]) -> dict[str, float]:
    n = len(docs) or 1
    df: Counter[str] = Counter()
    for d in docs:
        for term in set(d):
            df[term] += 1
    return {term: math.log((1 + n) / (1 + count)) + 1.0 for term, count in df.items()}


def _title_alignment(job_title: str, resume_text: str, role_category: str) -> float:
    t = job_title.lower()
    r = resume_text.lower()

    # Exact target role family alignment
    role_phrases = [
        ("product manager", 1.0),
        ("technical product manager", 1.0),
        ("associate product manager", 1.0),
        ("product analyst", 1.0),
        ("data analyst", 1.0),
        ("business analyst", 1.0),
        ("project manager", 1.0),
        ("program manager", 1.0),
        ("technical program manager", 1.0),
        ("ux researcher", 1.0),
        ("user researcher", 1.0),
        ("ux engineer", 1.0),
        ("product designer", 0.95),
        ("software engineer", 0.95),
        ("solutions engineer", 0.95),
        ("forward deployed engineer", 0.95),
        ("data scientist", 0.9),
        ("analytics engineer", 0.95),
        ("strategy & operations", 0.9),
        ("product operations", 0.9),
        ("analytics", 0.85),
    ]
    for phrase, weight in role_phrases:
        if phrase in t and (phrase in r or any(tok in r for tok in phrase.split() if len(tok) > 3)):
            return weight

    # Partial overlap on significant title words
    title_words = [
        w for w in re.findall(r"[a-z]+", t)
        if len(w) > 3 and w not in {"senior", "staff", "principal", "lead", "associate", "manager", "specialist", "intern", "summer", "2026", "2027", "new", "grad"}
    ]
    if title_words:
        hits = sum(1 for w in title_words if w in r)
        if hits > 0:
            return min(1.0, 0.35 + 0.55 * (hits / len(title_words)))

    # Known relevant categories get moderate alignment; unrelated 'Other' titles with zero word overlap get penalized sharply.
    if role_category in (
        "Product Manager",
        "Project Manager",
        "Program Manager",
        "Analyst",
        "UX / Design / Research",
        "Solutions / Consulting",
        "Data / ML / AI",
        "Software / Engineering",
        "Strategy & Ops",
    ):
        return 0.55
    if role_category == "Operations":
        return 0.35
    return 0.05


def _experience_fit(
    resume_years: int | None,
    jd_text: str,
    job_req_years: int | None = None,
    job_exp_level: str | None = None,
    max_required_years: int = 0,
) -> tuple[float, str]:
    req_years = job_req_years if job_req_years is not None else extract_years_experience(jd_text)
    if job_exp_level == "new_grad":
        return 1.0, "Entry-level / New Grad fit"
    if req_years is None:
        return 0.85, ""
    if req_years == 0:
        return 1.0, "0 yrs required (entry-level)"
    if req_years >= 1 and max_required_years == 0:
        return 0.25, f"Requires {req_years}+ yrs"
    if resume_years is None:
        return 0.65, f"Requires {req_years}+ yrs"
    if resume_years >= req_years:
        if resume_years - req_years >= 8:
            return 0.78, f"You have ~{resume_years} yrs vs {req_years}+ yrs requested"
        return 1.0, f"Meets {req_years}+ yrs requirement (~{resume_years} yrs)"
    gap = req_years - resume_years
    if gap <= 1:
        return 0.82, f"Close to {req_years}+ yrs requirement (~{resume_years} yrs)"
    if gap <= 2:
        return 0.6, f"Slightly below {req_years}+ yrs requirement (~{resume_years} yrs)"
    return 0.35, f"Requires {req_years}+ yrs (above ~{resume_years} yrs)"


def score_job_against_resume(
    job: dict[str, Any],
    resume_raw: str,
    resume_skills: list[str],
    resume_years: int | None,
    resume_tokens: list[str],
    idf: dict[str, float],
    max_required_years: int = 0,
) -> dict[str, Any]:
    jd_text = f"{job.get('title', '')}\n{job.get('department', '')}\n{job.get('description_text', '')}"
    jd_skills = extract_skills(jd_text)

    resume_skill_set = set(resume_skills)
    matched_skills = [s for s in jd_skills if s in resume_skill_set]
    missing_skills = [s for s in jd_skills if s not in resume_skill_set]

    # 1. Skill overlap (45%)
    if jd_skills:
        skill_ratio = len(matched_skills) / len(jd_skills)
        # Smooth boost so strong partial matches aren't overly crushed on dense JDs
        skill_score = min(1.0, (skill_ratio ** 0.8))
    else:
        skill_score = 0.55

    # 2. TF-IDF cosine similarity (25%)
    job_tokens = tokenize(jd_text)
    raw_cos = _cosine_tfidf(resume_tokens, job_tokens, idf)
    # Typical resume-vs-JD cosine sits around 0.08–0.45; scale sensibly to [0, 1]
    tfidf_score = min(1.0, raw_cos / 0.38)

    # 3. Title alignment (20%)
    title_score = _title_alignment(job.get("title", ""), resume_raw, job.get("role_category", "Other"))

    # 4. Seniority / Experience fit (10%)
    exp_score, exp_note = _experience_fit(
        resume_years,
        jd_text,
        job_req_years=job.get("required_years"),
        job_exp_level=job.get("experience_level"),
        max_required_years=max_required_years,
    )

    final_score = round((0.45 * skill_score + 0.25 * tfidf_score + 0.20 * title_score + 0.10 * exp_score) * 100, 1)
    final_score = max(0.0, min(100.0, final_score))

    reasons: list[str] = []
    if jd_skills:
        reasons.append(f"Matched {len(matched_skills)}/{len(jd_skills)} key skills")
    if matched_skills:
        reasons.append(f"Strong on {', '.join(matched_skills[:4])}")
    if exp_note:
        reasons.append(exp_note)
    if missing_skills:
        reasons.append(f"Missing: {', '.join(missing_skills[:3])}")

    return {
        "score": final_score,
        "matched_skills": matched_skills,
        "missing_skills": missing_skills,
        "reasoning": " · ".join(reasons) if reasons else "General role alignment based on text similarity.",
    }


def score_active_resume_against_all_jobs(only_unscored: bool = False) -> int:
    """Compute match scores for the active resume against active jobs (US-only when configured).

    When only_unscored=True, only scores jobs that do not yet have a match row for the active resume,
    keeping periodic scrapes fast even with 10,000+ jobs in the database.
    """
    settings = get_all_settings()
    us_only = bool(settings.get("us_only", True))
    max_required_years = int(settings.get("max_required_years", 0))

    with db_session() as conn:
        resume_row = conn.execute(
            "SELECT * FROM resumes WHERE is_active = 1 ORDER BY id DESC LIMIT 1"
        ).fetchone()
        if not resume_row:
            return 0
        resume_id = resume_row["id"]
        us_clause = "AND j.is_us = 1" if us_only else ""
        if only_unscored:
            job_rows = conn.execute(
                f"""
                SELECT j.* FROM jobs j
                LEFT JOIN job_matches jm ON jm.job_id = j.id AND jm.resume_id = ?
                WHERE j.is_active = 1 {us_clause} AND jm.job_id IS NULL
                """,
                (resume_id,),
            ).fetchall()
        else:
            job_rows = conn.execute(
                f"SELECT j.* FROM jobs j WHERE j.is_active = 1 {us_clause}"
            ).fetchall()
        if not job_rows:
            return 0

    resume_raw = resume_row["raw_text"]
    parsed = json.loads(resume_row["parsed_json"])
    resume_skills = parsed.get("skills", [])
    resume_years = parsed.get("years_of_experience")
    resume_tokens = tokenize(resume_raw)

    jobs = [dict(r) for r in job_rows]
    all_docs = [resume_tokens] + [
        tokenize(f"{j.get('title', '')} {j.get('description_text', '')}") for j in jobs
    ]
    idf = _compute_idf(all_docs)
    now = utc_now_iso()

    with db_session() as conn:
        for job in jobs:
            res = score_job_against_resume(
                job,
                resume_raw,
                resume_skills,
                resume_years,
                resume_tokens,
                idf,
                max_required_years=max_required_years,
            )
            conn.execute(
                """
                INSERT INTO job_matches (
                    job_id, resume_id, score, matched_skills_json, missing_skills_json,
                    reasoning, status, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'new', ?)
                ON CONFLICT(job_id, resume_id) DO UPDATE SET
                    score = excluded.score,
                    matched_skills_json = excluded.matched_skills_json,
                    missing_skills_json = excluded.missing_skills_json,
                    reasoning = excluded.reasoning,
                    updated_at = excluded.updated_at
                """,
                (
                    job["id"],
                    resume_id,
                    res["score"],
                    json.dumps(res["matched_skills"]),
                    json.dumps(res["missing_skills"]),
                    res["reasoning"],
                    now,
                ),
            )

    return len(jobs)
