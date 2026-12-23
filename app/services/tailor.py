from __future__ import annotations

import io
import re
from typing import Any

import docx
from docx.shared import Inches, Pt, RGBColor

from app.services.llm import call_llm_json, is_llm_configured
from app.services.skills import RELATED_TERM_CLUSTERS, extract_skills, extract_years_experience, tokenize


def _extract_jd_requirements(jd_text: str) -> dict[str, Any]:
    lines = [l.strip() for l in jd_text.splitlines() if l.strip()]
    must_have_text_parts: list[str] = []
    nice_to_have_text_parts: list[str] = []
    mode = "general"

    for line in lines:
        low = line.lower()
        if any(k in low for k in ("nice to have", "preferred", "bonus", "plus if")):
            mode = "nice"
            continue
        if any(k in low for k in ("requirements", "qualifications", "what you bring", "what we're looking for", "must have", "you have")):
            mode = "must"
            continue
        if mode == "nice":
            nice_to_have_text_parts.append(line)
        elif mode == "must":
            must_have_text_parts.append(line)

    all_skills = extract_skills(jd_text)
    must_skills = extract_skills("\n".join(must_have_text_parts)) if must_have_text_parts else all_skills
    nice_skills = [s for s in extract_skills("\n".join(nice_to_have_text_parts)) if s not in must_skills]
    for s in all_skills:
        if s not in must_skills and s not in nice_skills:
            nice_skills.append(s)

    return {
        "all_skills": all_skills,
        "must_have_skills": must_skills,
        "nice_to_have_skills": nice_skills,
        "required_years": extract_years_experience(jd_text),
    }


def _classify_gaps(jd_skills: list[str], resume_skills: list[str]) -> tuple[list[str], list[dict[str, str]], list[str]]:
    resume_set = set(resume_skills)
    exact_matches = [s for s in jd_skills if s in resume_set]
    wording_gaps: list[dict[str, str]] = []
    true_gaps: list[str] = []

    for skill in jd_skills:
        if skill in resume_set:
            continue
        related_on_resume: list[str] = []
        for cluster in RELATED_TERM_CLUSTERS:
            if skill in cluster:
                related_on_resume.extend([r for r in cluster if r in resume_set and r != skill])
        if related_on_resume:
            related_unique = sorted(set(related_on_resume))
            wording_gaps.append({
                "jd_term": skill,
                "related_on_resume": ", ".join(related_unique[:2]),
                "suggestion": f"You already show {related_unique[0]}; if you also did {skill}, name it explicitly so recruiter ATS searches find you.",
            })
        else:
            true_gaps.append(skill)

    return exact_matches, wording_gaps, true_gaps


def _rule_based_bullet_rewrites(
    bullets: list[str],
    jd_title: str,
    jd_text: str,
    missing_skills: list[str],
    wording_gaps: list[dict[str, str]],
) -> list[dict[str, str]]:
    if not bullets:
        return []
    jd_tokens = set(tokenize(f"{jd_title} {jd_text}"))
    ranked: list[tuple[int, str]] = []
    for b in bullets:
        bt = set(tokenize(b))
        overlap = len(bt & jd_tokens)
        ranked.append((overlap, b))
    ranked.sort(key=lambda x: x[0], reverse=True)
    top_bullets = [b for _, b in ranked[:6]]

    wg_terms = [w["jd_term"] for w in wording_gaps]
    hints = wg_terms + missing_skills
    suggestions: list[dict[str, str]] = []
    has_metric_re = re.compile(r"(\$\s?\d|\d+\s?%|\b\d+[xX]\b|\b\d+\+?\b)")

    for idx, orig in enumerate(top_bullets):
        target_kw = hints[idx] if idx < len(hints) else None
        needs_metric = not bool(has_metric_re.search(orig))
        suggested = orig.rstrip(".")

        notes: list[str] = []
        if target_kw and target_kw.lower() not in orig.lower():
            suggested = f"{suggested}, aligning directly with {target_kw} practices"
            notes.append(f"Weaves in JD term '{target_kw}' — keep only if factually true for this project.")
        if needs_metric:
            suggested = f"{suggested} (resulting in [X%] improvement / [Y] hours saved)"
            notes.append("Add a concrete metric (%, $, time saved, or scale) to strengthen skim impact.")
        if not notes:
            notes.append("Already strong — consider mirroring exact phrasing from the job description's top 3 responsibilities.")

        suggestions.append({
            "original": orig,
            "suggested": suggested + ".",
            "rationale": " ".join(notes),
            "added_keywords": target_kw if (target_kw and target_kw.lower() not in orig.lower()) else "",
        })
    return suggestions


def _rule_based_summary(
    jd_title: str,
    company_name: str,
    years_exp: int | None,
    exact_matches: list[str],
    wording_gaps: list[dict[str, str]],
) -> str:
    yrs_phrase = f"{years_exp}+ years of " if years_exp else ""
    strengths = ", ".join(exact_matches[:4]) if exact_matches else "cross-functional execution, product delivery, and data-driven decision-making"
    focus_tail = f" Experienced in {', '.join(w['jd_term'] for w in wording_gaps[:2])}." if wording_gaps else ""
    comp = f" at {company_name}" if company_name else ""
    return (
        f"Results-driven {jd_title} candidate with {yrs_phrase}experience delivering high-impact initiatives "
        f"across {strengths}.{focus_tail} Proven track record partnering with engineering, design, and "
        f"business stakeholders to ship measurable outcomes — excited to bring this rigor to the {jd_title} role{comp}."
    )


async def generate_tailoring_report(
    resume_raw: str,
    resume_parsed: dict[str, Any],
    jd_title: str,
    jd_text: str,
    company_name: str = "",
) -> dict[str, Any]:
    """Generate a role-specific ATS tailoring report with truthfulness guardrails."""
    reqs = _extract_jd_requirements(jd_text)
    jd_skills = reqs["all_skills"]
    resume_skills = resume_parsed.get("skills", [])
    bullets = resume_parsed.get("experience_bullets", [])
    years_exp = resume_parsed.get("years_of_experience")

    exact_matches, wording_gaps, true_gaps = _classify_gaps(jd_skills, resume_skills)
    current_score = round((len(exact_matches) / len(jd_skills)) * 100) if jd_skills else 65
    projected_gain = min(98, current_score + min(28, len(wording_gaps) * 8 + min(len(bullets), 5) * 2))

    # Default deterministic output
    summary_rewrite = _rule_based_summary(jd_title, company_name, years_exp, exact_matches, wording_gaps)
    bullet_rewrites = _rule_based_bullet_rewrites(bullets, jd_title, jd_text, true_gaps, wording_gaps)
    true_gap_questions = [
        f"Do you have any hands-on experience with {g}? If yes, add a concrete bullet; if not, leave it off your resume."
        for g in true_gaps[:8]
    ]
    mode = "deterministic"

    # Optional LLM upgrade if configured
    if is_llm_configured():
        prompt = f"""You are a truthfulness-first ATS & executive career coach for tech Product Manager, Project/Program Manager, and Analyst roles.

TARGET ROLE: {jd_title} at {company_name or 'the company'}
JOB DESCRIPTION (truncated):
{jd_text[:5000]}

CANDIDATE RESUME (truncated):
{resume_raw[:4500]}

EXACT MATCHES ALREADY ON RESUME: {exact_matches}
WORDING GAPS (related skills on resume): {[w['jd_term'] for w in wording_gaps]}
TRUE GAPS (DO NOT FABRICATE): {true_gaps}

Strict rules:
1. NEVER invent skills, tools, employers, or fake numbers. Use [X%] placeholders if suggesting where to add a metric.
2. Rewrite ONLY existing resume bullets so they mirror the JD's terminology clearly and concisely.
3. For true gaps, ask short clarifying questions instead of claiming the candidate has them.

Return strict JSON matching this schema:
{{
  "tailored_summary": "3-line ATS-friendly professional summary",
  "bullet_rewrites": [
    {{"original": "exact original bullet", "suggested": "rewritten bullet", "rationale": "why this improves ATS & recruiter skim", "added_keywords": "comma-separated terms"}}
  ],
  "true_gap_questions": ["question 1", "question 2"]
}}"""
        llm_data = await call_llm_json(prompt, system_prompt="Respond with valid JSON only. Never fabricate candidate experience.")
        if llm_data and isinstance(llm_data.get("bullet_rewrites"), list):
            mode = "llm"
            if llm_data.get("tailored_summary"):
                summary_rewrite = str(llm_data["tailored_summary"]).strip()
            rewrites: list[dict[str, str]] = []
            for item in llm_data["bullet_rewrites"][:8]:
                if isinstance(item, dict) and item.get("original") and item.get("suggested"):
                    rewrites.append({
                        "original": str(item["original"]),
                        "suggested": str(item["suggested"]),
                        "rationale": str(item.get("rationale", "")),
                        "added_keywords": str(item.get("added_keywords", "")),
                    })
            if rewrites:
                bullet_rewrites = rewrites
            if isinstance(llm_data.get("true_gap_questions"), list) and llm_data["true_gap_questions"]:
                true_gap_questions = [str(q) for q in llm_data["true_gap_questions"][:8]]

    return {
        "mode": mode,
        "target_title": jd_title,
        "company_name": company_name,
        "required_years": reqs["required_years"],
        "current_keyword_score": current_score,
        "projected_keyword_score": max(current_score, projected_gain),
        "exact_matches": exact_matches,
        "wording_gaps": wording_gaps,
        "true_gaps": true_gaps,
        "true_gap_questions": true_gap_questions,
        "tailored_summary": summary_rewrite,
        "bullet_rewrites": bullet_rewrites,
    }


def export_tailored_docx(
    resume_parsed: dict[str, Any],
    report: dict[str, Any],
    accepted_summary: str | None = None,
    accepted_bullets: list[dict[str, str]] | None = None,
) -> bytes:
    """Export a clean, single-column, ATS-safe DOCX incorporating accepted summary and bullet rewrites."""
    document = docx.Document()

    # Clean narrow margins, single-column layout, standard font (Calibri)
    for sec in document.sections:
        sec.top_margin = Inches(0.6)
        sec.bottom_margin = Inches(0.6)
        sec.left_margin = Inches(0.65)
        sec.right_margin = Inches(0.65)

    style = document.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(10.5)
    style.font.color.rgb = RGBColor(0x1F, 0x29, 0x37)

    # Header / contact lines (in document body, NOT inside Word header!)
    header_lines = resume_parsed.get("contact_header") or []
    if header_lines:
        name_p = document.add_paragraph()
        name_run = name_p.add_run(header_lines[0])
        name_run.bold = True
        name_run.font.size = Pt(16)
        name_p.paragraph_format.space_after = Pt(2)
        for line in header_lines[1:]:
            cp = document.add_paragraph(line)
            cp.paragraph_format.space_after = Pt(2)
            cp.runs[0].font.size = Pt(9.5)

    def add_section_heading(title: str) -> None:
        p = document.add_paragraph()
        p.paragraph_format.space_before = Pt(10)
        p.paragraph_format.space_after = Pt(3)
        r = p.add_run(title.upper())
        r.bold = True
        r.font.size = Pt(11)
        r.font.color.rgb = RGBColor(0x0F, 0x17, 0x2A)

    # Summary
    summary_text = (accepted_summary or report.get("tailored_summary") or resume_parsed.get("summary") or "").strip()
    if summary_text:
        add_section_heading("Summary")
        p = document.add_paragraph(summary_text)
        p.paragraph_format.space_after = Pt(4)

    # Skills (exact matches first for fast recruiter scanning)
    exact = report.get("exact_matches") or []
    all_resume_skills = resume_parsed.get("skills") or []
    ordered_skills = exact + [s for s in all_resume_skills if s not in exact]
    if ordered_skills:
        add_section_heading("Skills")
        p = document.add_paragraph(" · ".join(ordered_skills))
        p.paragraph_format.space_after = Pt(4)

    # Experience bullets with accepted replacements applied
    rewrite_map: dict[str, str] = {}
    source_rewrites = accepted_bullets if accepted_bullets is not None else (report.get("bullet_rewrites") or [])
    for item in source_rewrites:
        orig = (item.get("original") or "").strip()
        sugg = (item.get("suggested") or "").strip()
        if orig and sugg:
            rewrite_map[orig] = sugg

    exp_bullets = resume_parsed.get("experience_bullets") or []
    if exp_bullets:
        add_section_heading(f"Experience Highlights (Tailored for {report.get('target_title', 'Target Role')})")
        for b in exp_bullets:
            text = rewrite_map.get(b.strip(), b.strip())
            p = document.add_paragraph(text, style="List Bullet")
            p.paragraph_format.space_after = Pt(2)

    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()
