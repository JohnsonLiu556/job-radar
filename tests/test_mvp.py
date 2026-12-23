"""End-to-end verification tests for Job Radar MVP."""

from __future__ import annotations

import io
import os
import tempfile
from pathlib import Path

import docx
from fastapi.testclient import TestClient

# Point app DB to a temporary file before importing app.main
TMP_DIR = tempfile.TemporaryDirectory()
os.environ["JOB_RADAR_DB_PATH"] = str(Path(TMP_DIR.name) / "test_job_radar.db")

from datetime import datetime, timedelta, timezone
from app.main import app  # noqa: E402
from app.db import db_session, utc_now_iso  # noqa: E402
from app.scrapers.ats import _parse_workday_posted_on, detect_ats_from_url  # noqa: E402
from app.scrapers.jsearch import parse_jsearch_item  # noqa: E402
from app.services.discord_notify import format_job_embed  # noqa: E402
from app.services.skills import classify_experience_level, extract_years_experience, is_us_location  # noqa: E402


def _make_sample_pm_docx() -> bytes:
    doc = docx.Document()
    doc.add_paragraph("Jordan Taylor")
    doc.add_paragraph("jordan.taylor@example.com | (415) 555-0192 | linkedin.com/in/jordantaylor")
    doc.add_paragraph("SUMMARY")
    doc.add_paragraph(
        "Product Manager with 5 years of experience launching B2B SaaS products, leading cross-functional "
        "engineering and design teams, and driving growth using SQL, A/B testing, and product analytics."
    )
    doc.add_paragraph("EXPERIENCE")
    doc.add_paragraph("Senior Product Manager, Acme Cloud (2022 - Present)")
    bullets = [
        "Led product roadmap and PRDs for self-serve onboarding, increasing activation by 24% across 150K users.",
        "Partnered with engineering and design via Agile Scrum sprints in Jira to ship 3 API platform launches on time.",
        "Analyzed funnel conversion and cohort retention in SQL and Amplitude to prioritize $1.2M ARR growth bets.",
        "Designed and executed 14 A/B testing experiments that reduced customer churn by 18%.",
    ]
    for b in bullets:
        doc.add_paragraph(f"- {b}")

    doc.add_paragraph("Product Analyst, Beta Systems (2020 - 2022)")
    bullets2 = [
        "Built executive dashboards in Tableau and Looker tracking KPIs and OKRs across 6 product workstreams.",
        "Coordinated cross-functional stakeholder alignment for quarterly forecasting and pricing reviews.",
        "Automated weekly reporting pipelines using Python and SQL, saving 12 hours per week.",
        "Managed risk tracking and deliverables for a 4-month data migration program.",
    ]
    for b in bullets2:
        doc.add_paragraph(f"- {b}")

    doc.add_paragraph("SKILLS")
    doc.add_paragraph(
        "Product Strategy, Product Roadmap, PRDs, SQL, Python, Tableau, Looker, Amplitude, "
        "A/B Testing, Agile, Scrum, Jira, OKRs, Stakeholder Management, APIs, B2B SaaS, Pricing"
    )
    doc.add_paragraph("EDUCATION")
    doc.add_paragraph("B.S. in Industrial Engineering & Operations Research, UC Berkeley (2020)")

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def run_tests() -> None:
    with TestClient(app) as client:
        # 0. Experience-year & seniority classifier unit tests
        assert extract_years_experience("0-1 years of experience in product analytics") == 0
        assert extract_years_experience("Requires 1+ years in analytics and SQL") == 1
        assert extract_years_experience("3-5 years product management experience") == 3
        assert extract_years_experience("Must hold a 4-year bachelor's degree in CS") is None
        assert extract_years_experience("Minimum of 2 years working with stakeholders") == 2
        assert classify_experience_level("Intern Program Manager", "5+ years of program management experience") == ("mid_senior", 5)
        assert classify_experience_level("Product Manager, New Grad (2027)", "Graduating in 2027 with a bachelor's degree") == ("new_grad", 0)
        assert classify_experience_level("Staff Product Manager", "No years listed here") == ("mid_senior", None)
        assert classify_experience_level("Associate Product Manager Intern", "Summer internship") == ("intern", 0)
        assert classify_experience_level("Junior Data Analyst", "SQL and dashboards") == ("new_grad", 0)
        assert classify_experience_level("Product Manager, Compute", "Proven track record shipping large-scale ML infra") == ("mid_senior", None)
        assert classify_experience_level("Integration Engineer 4", "") == ("mid_senior", None)
        assert classify_experience_level("Product Analyst", "") == ("mid_senior", None)
        assert classify_experience_level("Integration Engineer", "Bachelor's Degree\nAt least 4 years of experience designing and maintaining cross-platform integrations") == ("mid_senior", 4)
        assert classify_experience_level("Enterprise Business Development Representative", "[2+] years of professional experience (preferably 1+ of BDR or SDR) with a proven record of self-sourcing") == ("mid_senior", 2)
        assert classify_experience_level("Product Support Specialist", "Minimum qualifications: Several years of technical product support experience at a high-growth tech company.") == ("mid_senior", None)
        assert classify_experience_level("Process Engineer- Off Shift", "· 3 years of experience in a Manufacturing Environment\n· Bachelor's degree in engineering") == ("mid_senior", 3)
        print("[PASS] Experience-year & seniority classifier unit tests")

        # 0b. US location classifier unit tests
        assert is_us_location("Austin, TX") is True
        assert is_us_location("San Francisco") is True
        assert is_us_location("US") is True
        assert is_us_location("In-Office", "Product Manager Intern (2027) - Austin, TX") is True
        assert is_us_location("Amsterdam, Netherlands") is False
        assert is_us_location("London, UK") is False
        assert is_us_location("Singapore") is False
        assert is_us_location("In-Office", "Product Manager Intern (2027) - Lisbon, PT") is False
        assert is_us_location("San Francisco, CA | London, UK") is True
        assert is_us_location("Peru - Lima", "ESPECIALISTA DE BI") is False
        assert is_us_location("San Jose, Costa Rica") is False
        assert is_us_location("Remote", "Analyst", "Must be authorized to work in the United States. Salary $80,000 USD.") is True
        assert is_us_location("Remote", "Analyst", "Trabajo remoto en Latinoamérica, salario en PEN.") is False
        assert is_us_location("Antwerp, Belgium | UK Glasgow 35 hrs | ESP Madrid- 39 hours | UK Greenock 35 hrs") is False
        assert is_us_location("4 Locations", "Analyst", "Prepare SMO quotes for clients in EMEA. Manage UK accounts.") is False
        print("[PASS] US location classifier unit tests")

        # 0c. Workday URL detection & relative date parsing
        assert detect_ats_from_url("https://chevron.wd5.myworkdayjobs.com/jobs") == ("workday", "https://chevron.wd5.myworkdayjobs.com/jobs")
        assert _parse_workday_posted_on("Posted Today") is not None
        assert _parse_workday_posted_on("Posted Yesterday") is not None
        assert _parse_workday_posted_on("Posted 2 Days Ago") is not None
        parsed_js = parse_jsearch_item({
            "job_id": "js123",
            "employer_name": "Acme Health",
            "job_title": "Entry Level Product Analyst",
            "job_city": "New York",
            "job_state": "NY",
            "job_country": "US",
            "job_is_remote": False,
            "job_apply_link": "https://example.com/apply/js123",
            "job_description": "Recent graduate role using SQL and Python for healthcare analytics.",
            "job_posted_at_datetime_utc": "2026-12-22T10:00:00.000Z",
        })
        assert parsed_js and parsed_js["company_name"] == "Acme Health" and "NY" in parsed_js["location"]
        print("[PASS] Workday & JSearch parser unit tests")

        # 1. Health & Index
        r = client.get("/api/health")
        assert r.status_code == 200 and r.json()["status"] == "ok", r.text
        r = client.get("/")
        assert r.status_code == 200 and "Job Radar" in r.text, r.status_code
        print("[PASS] Health endpoint and SPA index.html")

        # 2. Resume DOCX upload, parsing & ATS audit
        sample_docx = _make_sample_pm_docx()
        r = client.post(
            "/api/resume/upload",
            files={"file": ("jordan_pm_resume.docx", sample_docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        )
        assert r.status_code == 200, r.text
        res_data = r.json()
        ats_score = res_data["ats_audit"]["ats_readiness_score"]
        skills = res_data["parsed"]["skills"]
        bullets = res_data["parsed"]["experience_bullets"]
        assert ats_score >= 70, f"Unexpected ATS score: {ats_score}"
        assert "SQL" in skills and "Product Roadmap" in skills, f"Missing expected skills in {skills}"
        assert len(bullets) >= 6, f"Expected >= 6 bullets, got {len(bullets)}"
        print(f"[PASS] Resume DOCX upload — ATS score {ats_score}/100, {len(skills)} skills, {len(bullets)} bullets")

        # 3. Custom company auto-detection & cross-industry seeding
        seeded = client.get("/api/companies").json()
        industries = {c["industry"] for c in seeded}
        assert {"Tech", "Healthcare", "Oil & Energy", "Finance"}.issubset(industries), f"Missing industries: {industries}"
        r = client.post("/api/companies", json={"url_or_slug": "https://boards.greenhouse.io/figma"})
        assert r.status_code == 200, r.text
        assert r.json()["ats_type"] == "greenhouse" and r.json()["slug_or_url"] == "figma", r.json()

        r = client.post("/api/companies", json={"url_or_slug": "https://jobs.ashbyhq.com/cursor", "name": "Cursor", "industry": "Tech"})
        assert r.status_code == 200, r.text
        assert r.json()["ats_type"] == "ashby", r.json()
        print(f"[PASS] Custom company URL auto-detection & cross-industry seeding ({len(seeded)} sources across {len(industries)} industries)")

        # 4. Live scrape against a couple of fast seeded companies
        companies = client.get("/api/companies").json()
        target_names = {"Stripe", "Linear", "Discord", "Notion", "Oscar Health"}
        target_ids = [c["id"] for c in companies if c["name"] in target_names]
        assert target_ids, "Expected seeded companies"
        total_added = 0
        for cid in target_ids:
            sr = client.post(f"/api/scrape?company_id={cid}")
            assert sr.status_code == 200, sr.text
            sdata = sr.json()
            assert sdata["companies_ok"] == 1, f"Scrape error: {sdata}"
            total_added += sdata["jobs_added"]
        assert total_added > 0, "Expected jobs ingested across seeded companies"
        hc_jobs = client.get("/api/jobs?industry=Healthcare&experience_level=all&us_only=false&max_age_days=0").json()["jobs"]
        assert len(hc_jobs) > 0, "Expected Healthcare jobs from Oscar Health"
        print(f"[PASS] Live ATS scrape across {len(target_ids)} companies — {total_added} roles ingested ({len(hc_jobs)} Healthcare)")

        # 5. Jobs feed & match scoring (both all levels and strict entry-level filter)
        jr_all = client.get("/api/jobs?sort=score&experience_level=all&us_only=false&max_age_days=0")
        assert jr_all.status_code == 200, jr_all.text
        jobs = jr_all.json()["jobs"]
        assert len(jobs) == min(total_added, 150), f"Expected {min(total_added, 150)} jobs, got {len(jobs)}"
        top_job = jobs[0]
        assert top_job["match_score"] is not None and top_job["match_score"] > 0, top_job

        jr_entry = client.get("/api/jobs?sort=score&experience_level=entry&us_only=false&max_age_days=0")
        assert jr_entry.status_code == 200, jr_entry.text
        entry_jobs = jr_entry.json()["jobs"]
        for ej in entry_jobs:
            assert ej["experience_level"] in ("new_grad", "entry_unspecified"), f"Leaked non-entry job: {ej['title']} ({ej['experience_level']})"
            assert ej["required_years"] in (None, 0), f"Leaked 1+ yr job: {ej['title']} (req={ej['required_years']})"
        print(f"[PASS] Matching & entry filter — {len(entry_jobs)}/{len(jobs)} strictly entry-level (top overall: {top_job['title']} at {top_job['company_name']}, {top_job['match_score']}%)")

        # 5b. US-only filter verification
        jr_us = client.get("/api/jobs?sort=score&experience_level=entry&us_only=true&max_age_days=0")
        assert jr_us.status_code == 200, jr_us.text
        us_jobs = jr_us.json()["jobs"]
        for uj in us_jobs:
            assert uj["is_us"] == 1, f"Leaked non-US job: {uj['title']} ({uj['location']})"
        print(f"[PASS] US-only filter — {len(us_jobs)}/{len(entry_jobs)} entry-level jobs are in the US")

        # 5b2. Max job age (2 days) filter & Discord embed verification
        now_dt = datetime.now(timezone.utc)
        old_iso = (now_dt - timedelta(days=10)).replace(microsecond=0).isoformat()
        fresh_iso = (now_dt - timedelta(hours=1)).replace(microsecond=0).isoformat()
        cid = companies[0]["id"]
        with db_session() as conn:
            conn.execute(
                """INSERT INTO jobs (company_id, company_name, title, location, url, posted_at, first_seen_at, last_seen_at, is_active, role_category, experience_level, required_years, is_us, dedup_hash)
                   VALUES (?, 'TestCo', 'Fresh Associate Analyst', 'New York, NY', 'https://example.com/fresh', ?, ?, ?, 1, 'Analyst', 'new_grad', 0, 1, 'hash_fresh_test')""",
                (cid, fresh_iso, fresh_iso, fresh_iso),
            )
            conn.execute(
                """INSERT INTO jobs (company_id, company_name, title, location, url, posted_at, first_seen_at, last_seen_at, is_active, role_category, experience_level, required_years, is_us, dedup_hash)
                   VALUES (?, 'TestCo', 'Stale Associate Analyst', 'New York, NY', 'https://example.com/stale', ?, ?, ?, 1, 'Analyst', 'new_grad', 0, 1, 'hash_stale_test')""",
                (cid, old_iso, old_iso, old_iso),
            )
            conn.execute(
                """INSERT INTO jobs (company_id, company_name, title, location, description_text, url, posted_at, first_seen_at, last_seen_at, is_active, role_category, experience_level, required_years, is_us, dedup_hash)
                   VALUES (?, 'TestCo', 'TripleTree - Investment Banking Associate', 'New York, NY', 'Full job description text exceeding eighty characters for testing the excluded keyword filter.', 'https://example.com/ib', ?, ?, ?, 1, 'Other', 'entry_unspecified', 0, 1, 'hash_ib_test')""",
                (cid, fresh_iso, fresh_iso, fresh_iso),
            )
        fresh_titles = {j["title"] for j in client.get("/api/jobs?experience_level=new_grad&us_only=true&max_age_days=2").json()["jobs"]}
        all_age_titles = {j["title"] for j in client.get("/api/jobs?experience_level=new_grad&us_only=true&max_age_days=0").json()["jobs"]}
        all_entry_fresh = {j["title"] for j in client.get("/api/jobs?experience_level=entry&us_only=true&max_age_days=2").json()["jobs"]}
        assert "Fresh Associate Analyst" in fresh_titles and "Stale Associate Analyst" not in fresh_titles, fresh_titles
        assert "Fresh Associate Analyst" in all_age_titles and "Stale Associate Analyst" in all_age_titles, all_age_titles
        assert "TripleTree - Investment Banking Associate" not in all_entry_fresh, "Investment banking role leaked past excluded_keywords!"
        embed = format_job_embed({"title": "Fresh Associate Analyst", "company_name": "TestCo", "url": "https://example.com/fresh", "match_score": 82, "experience_level": "new_grad", "matched_skills": ["SQL", "Python"], "posted_at": fresh_iso})
        assert embed["title"] == "Fresh Associate Analyst" and embed["color"] == 0x34D399 and len(embed["fields"]) >= 5
        print("[PASS] 2-day freshness filter & Discord embed formatting")

        # 5c. Adjacent role suggestions
        sug_r = client.get("/api/resume/suggestions")
        assert sug_r.status_code == 200, sug_r.text
        suggestions = sug_r.json()["suggestions"]
        assert len(suggestions) >= 1, "Expected at least 1 adjacent role suggestion"
        assert "role_title" in suggestions[0] and "why_you_qualify" in suggestions[0]
        print(f"[PASS] Adjacent role suggestions — {len(suggestions)} roles suggested (top: {suggestions[0]['role_title']} {suggestions[0]['fit_score']}%)")

        # 6. Status update
        st_r = client.patch(f"/api/jobs/{top_job['id']}/status", json={"status": "saved"})
        assert st_r.status_code == 200 and st_r.json()["status"] == "saved"
        saved_jobs = client.get("/api/jobs?status=saved&experience_level=all&us_only=false&max_age_days=0").json()["jobs"]
        assert len(saved_jobs) == 1
        print("[PASS] Job status tracking (saved)")

        # 7. Tailor Studio & DOCX export
        tr = client.post("/api/tailor", json={"job_id": top_job["id"]})
        assert tr.status_code == 200, tr.text
        tdata = tr.json()
        report_id = tdata["id"]
        rep = tdata["report"]
        assert rep["projected_keyword_score"] >= rep["current_keyword_score"]
        assert len(rep["bullet_rewrites"]) >= 1

        ex = client.post(f"/api/tailor/{report_id}/export-docx")
        assert ex.status_code == 200, ex.status_code
        assert ex.content[:2] == b"PK", "Exported file is not a valid DOCX zip archive"
        # Confirm python-docx can open exported bytes cleanly
        exported_doc = docx.Document(io.BytesIO(ex.content))
        assert len(exported_doc.paragraphs) > 5
        print(f"[PASS] Tailor studio ({rep['current_keyword_score']}% -> {rep['projected_keyword_score']}%) & valid DOCX export ({len(ex.content)} bytes)")

        # 8. Settings round-trip (incl. max_job_age_days, Discord & JSearch key masking)
        fake_hook = "https://discord.com/api/webhooks/123456789/abcdefGHIJKL"
        fake_jsearch = "rapidapi_key_1234567890abcdef"
        sr = client.put(
            "/api/settings",
            json={
                "scrape_interval_minutes": 45,
                "max_job_age_days": 2,
                "discord_webhook_url": fake_hook,
                "discord_min_score": 60,
                "jsearch_api_key": fake_jsearch,
                "jsearch_interval_hours": 8,
            },
        )
        assert sr.status_code == 200
        sbody = sr.json()
        assert sbody["scrape_interval_minutes"] == 45
        assert sbody["max_job_age_days"] == 2
        assert sbody["discord_min_score"] == 60
        assert sbody["has_discord_webhook"] is True
        assert fake_hook not in sbody["discord_webhook_masked"] and "..." in sbody["discord_webhook_masked"]
        assert sbody["has_jsearch_api_key"] is True
        assert sbody["jsearch_interval_hours"] == 8
        assert fake_jsearch not in sbody["jsearch_api_key_masked"] and "..." in sbody["jsearch_api_key_masked"]
        print("[PASS] Settings update, Discord & JSearch key masking & scheduler reschedule")

    print("\nALL MVP CHECKS PASSED!")


if __name__ == "__main__":
    run_tests()
