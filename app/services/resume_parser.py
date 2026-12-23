from __future__ import annotations

import io
import re
from datetime import datetime
from typing import Any

import docx
import pymupdf

from app.services.skills import ACTION_VERBS, extract_skills, extract_years_experience

SECTION_HEADING_PATTERNS: dict[str, re.Pattern[str]] = {
    "summary": re.compile(r"^(summary|professional summary|executive summary|profile|about|objective)\s*:?$", re.I),
    "experience": re.compile(r"^(experience|work experience|professional experience|employment|employment history|career history)\s*:?$", re.I),
    "education": re.compile(r"^(education|academic background|academics)\s*:?$", re.I),
    "skills": re.compile(r"^(skills|technical skills|core competencies|competencies|tools|tools\s*&\s*technologies|key skills)\s*:?$", re.I),
    "projects": re.compile(r"^(projects|selected projects|key projects)\s*:?$", re.I),
    "certifications": re.compile(r"^(certifications|certificates|licenses|licenses\s*&\s*certifications)\s*:?$", re.I),
}

EMAIL_RE = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")
PHONE_RE = re.compile(r"(?:\+?1[-.\s]?)?\(?\d{3}\)?[-.\s]\d{3}[-.\s]\d{4}")
LINKEDIN_RE = re.compile(r"linkedin\.com/in/[a-zA-Z0-9_-]+", re.I)
METRIC_RE = re.compile(r"(\$\s?\d|\d+\s?%|\b\d+[xX]\b|\b\d+(?:\.\d+)?[kKmMbB]\b|\b\d{1,3}(?:,\d{3})+\b|\b\d+\+?\s*(?:users|customers|teams|projects|products|stakeholders|engineers|million|thousand|hours|days|weeks|months|quarters|countries|markets|clients|revenue|arr|mrr|kpi|okr))", re.I)
YEAR_RANGE_RE = re.compile(r"\b(20\d{2}|199\d)\s*[-–—to]+\s*(20\d{2}|present|current|now)\b", re.I)


def extract_text_and_hazards_pdf(file_bytes: bytes) -> tuple[str, dict[str, Any]]:
    doc = pymupdf.open(stream=file_bytes, filetype="pdf")
    pages_text: list[str] = []
    image_count = 0
    multi_column_pages = 0
    header_contact = False

    for page in doc:
        pages_text.append(page.get_text("text"))
        image_count += len(page.get_images(full=True))
        blocks = [b for b in page.get_text("blocks") if b[6] == 0 and len(str(b[4]).strip()) > 15]
        page_w = page.rect.width or 612
        # Heuristic: detect >= 3 blocks in left half and >= 3 blocks in right half with non-overlapping x ranges
        left_blocks = [b for b in blocks if b[2] < page_w * 0.52]
        right_blocks = [b for b in blocks if b[0] > page_w * 0.45]
        if len(left_blocks) >= 3 and len(right_blocks) >= 3:
            multi_column_pages += 1
        # Contact info trapped very close to top margin (< 36pt)
        for b in blocks:
            if b[1] < 36 and (EMAIL_RE.search(str(b[4])) or PHONE_RE.search(str(b[4]))):
                header_contact = True

    doc.close()
    raw_text = "\n".join(pages_text).strip()
    return raw_text, {
        "file_type": "pdf",
        "page_count": len(pages_text),
        "has_multi_column": multi_column_pages > 0,
        "multi_column_pages": multi_column_pages,
        "embedded_images": image_count,
        "has_tables": False,
        "table_count": 0,
        "contact_in_header_footer": header_contact,
    }


def extract_text_and_hazards_docx(file_bytes: bytes) -> tuple[str, dict[str, Any]]:
    document = docx.Document(io.BytesIO(file_bytes))
    lines: list[str] = []
    for para in document.paragraphs:
        t = para.text.strip()
        if t:
            lines.append(t)

    table_count = len(document.tables)
    for table in document.tables:
        for row in table.rows:
            row_vals = [" ".join(cell.text.split()) for cell in row.cells if cell.text.strip()]
            if row_vals:
                lines.append(" | ".join(row_vals))

    # Inspect headers/footers for contact info trapped outside body
    header_footer_text_parts: list[str] = []
    for sec in document.sections:
        for hf in (sec.header, sec.footer):
            if hf:
                for p in hf.paragraphs:
                    if p.text.strip():
                        header_footer_text_parts.append(p.text.strip())
    hf_text = "\n".join(header_footer_text_parts)
    contact_in_hf = bool(EMAIL_RE.search(hf_text) or PHONE_RE.search(hf_text))

    # Check embedded images in docx XML
    image_count = sum(1 for rel in document.part.rels.values() if "image" in str(rel.reltype).lower())

    return "\n".join(lines).strip(), {
        "file_type": "docx",
        "page_count": None,
        "has_multi_column": False,
        "multi_column_pages": 0,
        "embedded_images": image_count,
        "has_tables": table_count > 0,
        "table_count": table_count,
        "contact_in_header_footer": contact_in_hf,
    }


def _clean_bullet(line: str) -> str:
    return re.sub(r"^\s*(?:[•●▪◦\-–—*]|\d+[.)])\s*", "", line).strip()


def _detect_sections(lines: list[str]) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {"header": []}
    current = "header"
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        matched_section: str | None = None
        if len(stripped) <= 45:
            for sec_name, pat in SECTION_HEADING_PATTERNS.items():
                if pat.match(stripped):
                    matched_section = sec_name
                    break
        if matched_section:
            current = matched_section
            sections.setdefault(current, [])
        else:
            sections.setdefault(current, []).append(stripped)
    return sections


def _estimate_years_from_ranges(text: str) -> int | None:
    current_year = datetime.now().year
    ranges = YEAR_RANGE_RE.findall(text)
    if not ranges:
        return extract_years_experience(text)
    start_years: list[int] = []
    end_years: list[int] = []
    for start_s, end_s in ranges:
        s_y = int(start_s)
        e_y = current_year if end_s.lower() in ("present", "current", "now") else int(end_s)
        if 1990 <= s_y <= current_year and s_y <= e_y <= current_year + 1:
            start_years.append(s_y)
            end_years.append(e_y)
    if not start_years:
        return extract_years_experience(text)
    span = max(end_years) - min(start_years)
    return max(1, min(span, 25))


def _extract_bullets(experience_lines: list[str], fallback_lines: list[str]) -> list[str]:
    source = experience_lines if experience_lines else fallback_lines
    bullets: list[str] = []
    bullet_prefix_re = re.compile(r"^\s*(?:[•●▪◦\-–—*]|\d+[.)])\s+")
    for line in source:
        is_bullet = bool(bullet_prefix_re.match(line))
        cleaned = _clean_bullet(line)
        if len(cleaned) < 28 or len(cleaned) > 420:
            continue
        if is_bullet:
            bullets.append(cleaned)
        else:
            # Accept action-verb-led sentences inside experience section
            first_word = re.sub(r"[^a-zA-Z]", "", cleaned.split()[0]).lower() if cleaned.split() else ""
            if first_word in ACTION_VERBS and len(cleaned.split()) >= 7:
                bullets.append(cleaned)
    return bullets[:40]


def parse_resume_and_audit(raw_text: str, hazards: dict[str, Any] | None = None) -> tuple[dict[str, Any], dict[str, Any]]:
    """Parse resume text into structured fields and run an ATS parseability audit."""
    hazards = hazards or {
        "file_type": "text",
        "page_count": None,
        "has_multi_column": False,
        "multi_column_pages": 0,
        "embedded_images": 0,
        "has_tables": False,
        "table_count": 0,
        "contact_in_header_footer": False,
    }

    lines = [l.strip() for l in raw_text.splitlines() if l.strip()]
    sections = _detect_sections(lines)
    words = raw_text.split()
    word_count = len(words)

    skills = extract_skills(raw_text)
    exp_lines = sections.get("experience", [])
    bullets = _extract_bullets(exp_lines, lines)
    summary_text = " ".join(sections.get("summary", []))[:600]
    years_exp = _estimate_years_from_ranges(raw_text)

    has_email = bool(EMAIL_RE.search(raw_text))
    has_phone = bool(PHONE_RE.search(raw_text))
    has_linkedin = bool(LINKEDIN_RE.search(raw_text))

    # Quantified bullet ratio
    quantified_bullets = [b for b in bullets if METRIC_RE.search(b)]
    quant_ratio = (len(quantified_bullets) / len(bullets)) if bullets else 0.0

    # Action verb start ratio
    action_starts = 0
    for b in bullets:
        fw = re.sub(r"[^a-zA-Z]", "", b.split()[0]).lower() if b.split() else ""
        if fw in ACTION_VERBS:
            action_starts += 1
    action_ratio = (action_starts / len(bullets)) if bullets else 0.0

    # Build ATS checklist & compute score (start at 100, deduct for real issues)
    checks: list[dict[str, str]] = []
    score = 100

    # 1. Layout hazards
    if hazards.get("has_multi_column"):
        score -= 18
        checks.append({
            "label": "Single-column layout",
            "status": "fail",
            "detail": f"Detected multi-column layout on {hazards['multi_column_pages']} page(s). ATS parsers can scramble text order across columns.",
        })
    else:
        checks.append({
            "label": "Single-column layout",
            "status": "pass",
            "detail": "Clean top-to-bottom reading order detected.",
        })

    if hazards.get("has_tables"):
        score -= 12
        checks.append({
            "label": "No layout tables",
            "status": "warn",
            "detail": f"Found {hazards['table_count']} table(s) in DOCX. Avoid tables for formatting; use standard paragraphs/tabs.",
        })
    else:
        checks.append({
            "label": "No layout tables",
            "status": "pass",
            "detail": "No tables detected that could confuse older ATS parsers.",
        })

    if hazards.get("embedded_images", 0) > 0:
        score -= 10
        checks.append({
            "label": "No graphics/images",
            "status": "warn",
            "detail": f"Detected {hazards['embedded_images']} embedded image(s)/icon(s). ATS parsers ignore text inside graphics.",
        })
    else:
        checks.append({
            "label": "No graphics/images",
            "status": "pass",
            "detail": "Pure machine-readable text with no embedded graphics.",
        })

    if hazards.get("contact_in_header_footer"):
        score -= 8
        checks.append({
            "label": "Contact info in body",
            "status": "warn",
            "detail": "Email/phone detected in header or footer. Some ATS tools skip headers/footers—place contact info in the main body.",
        })
    else:
        checks.append({
            "label": "Contact info in body",
            "status": "pass",
            "detail": "Contact details are not trapped in document headers/footers.",
        })

    # 2. Structural completeness
    found_headings = [k for k in ("summary", "experience", "education", "skills") if k in sections]
    missing_core = [k for k in ("experience", "education", "skills") if k not in sections]
    if missing_core:
        score -= 6 * len(missing_core)
        checks.append({
            "label": "Standard section headings",
            "status": "warn",
            "detail": f"Missing standard heading(s): {', '.join(h.title() for h in missing_core)}. Found: {', '.join(h.title() for h in found_headings) or 'none'}.",
        })
    else:
        checks.append({
            "label": "Standard section headings",
            "status": "pass",
            "detail": f"Found standard ATS headings: {', '.join(h.title() for h in found_headings)}.",
        })

    # Contact completeness
    if has_email and (has_phone or has_linkedin):
        checks.append({
            "label": "Contact details present",
            "status": "pass",
            "detail": f"Email: yes · Phone: {'yes' if has_phone else 'no'} · LinkedIn: {'yes' if has_linkedin else 'no'}.",
        })
    else:
        score -= 8
        checks.append({
            "label": "Contact details present",
            "status": "fail" if not has_email else "warn",
            "detail": "Make sure your email and phone/LinkedIn URL are clearly listed in plain text at the top.",
        })

    # Word count
    if 350 <= word_count <= 950:
        checks.append({
            "label": "Resume length (word count)",
            "status": "pass",
            "detail": f"{word_count} words (sweet spot is 400–900 words for 1–2 pages).",
        })
    elif word_count < 350:
        score -= 10
        checks.append({
            "label": "Resume length (word count)",
            "status": "warn",
            "detail": f"{word_count} words — looks thin. Aim for 400–900 words with concrete achievements.",
        })
    else:
        score -= 5
        checks.append({
            "label": "Resume length (word count)",
            "status": "warn",
            "detail": f"{word_count} words — slightly verbose. Tighten bullets to keep recruiter skim effortless.",
        })

    # Quantified impact
    if quant_ratio >= 0.45:
        checks.append({
            "label": "Quantified impact",
            "status": "pass",
            "detail": f"{len(quantified_bullets)}/{len(bullets)} bullets ({int(quant_ratio * 100)}%) contain measurable metrics.",
        })
    elif quant_ratio >= 0.2:
        score -= 6
        checks.append({
            "label": "Quantified impact",
            "status": "warn",
            "detail": f"{len(quantified_bullets)}/{len(bullets)} bullets ({int(quant_ratio * 100)}%) contain numbers/metrics. Aim for 50%+.",
        })
    else:
        score -= 12
        checks.append({
            "label": "Quantified impact",
            "status": "fail",
            "detail": f"Only {len(quantified_bullets)}/{len(bullets)} bullets include numbers. Add %, $, time saved, or scale metrics.",
        })

    # Action verbs
    if bullets and action_ratio >= 0.65:
        checks.append({
            "label": "Strong action verbs",
            "status": "pass",
            "detail": f"{int(action_ratio * 100)}% of bullets start with strong action verbs.",
        })
    elif bullets:
        score -= 5
        checks.append({
            "label": "Strong action verbs",
            "status": "warn",
            "detail": f"{int(action_ratio * 100)}% of bullets start with strong action verbs. Start bullets with verbs like Led, Shipped, Analyzed, Reduced.",
        })

    score = max(10, min(100, score))

    parsed = {
        "summary": summary_text,
        "skills": skills,
        "experience_bullets": bullets,
        "years_of_experience": years_exp,
        "word_count": word_count,
        "sections_found": list(sections.keys()),
        "has_email": has_email,
        "has_phone": has_phone,
        "has_linkedin": has_linkedin,
        "contact_header": lines[:3],
    }

    audit = {
        "ats_readiness_score": score,
        "hazards": hazards,
        "word_count": word_count,
        "bullet_count": len(bullets),
        "quantified_bullet_count": len(quantified_bullets),
        "quantified_ratio": round(quant_ratio, 2),
        "checks": checks,
    }

    return parsed, audit
