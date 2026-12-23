# Job Radar

Personal job discovery, resume screening, and ATS tailoring web application built for **entry-level / new-grad white-collar roles** across Tech, Startups, Fortune 500 enterprises, Healthcare, Finance, Consulting, Aerospace, Media, and Energy.

## Quick Start

```bash
git clone https://github.com/JohnsonLiu556/job-radar.git
cd job-radar

# Create a virtual environment and install dependencies (using uv or standard pip)
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Start the local server
./run.sh
```

Then open **http://localhost:8000** in your browser.

*(If you use [`uv`](https://docs.astral.sh/uv/), you can replace the venv/pip lines with `uv venv && uv pip install -r requirements.txt`.)*

## Features

- **Multi-ATS & VC Portfolio Scraping:** Natively scrapes **Greenhouse, Lever, Ashby, Workday, and SmartRecruiters** boards, plus **Simplify New-Grad Positions**, **Y Combinator Jobs**, generic career pages (with automatic ATS / JSON-LD detection), and a **34-firm VC Portfolio Startup Importer**.
- **Hands-Off Background Auto-Scrape:** Built-in `APScheduler` with a top-bar **Auto ON/OFF** toggle (default every 15 minutes), incremental scoring, and automatic inactive-job cleanup.
- **Strict Entry-Level, US-Only & White-Collar Filters:** Filters to US locations (strict allowlist), `0`-year entry-level / new-grad / intern roles, customizable blocked keywords, and configurable freshness windows (default: last 48 hours).
- **Discord Webhook Alerts:** Instant Discord notifications for newly discovered matching roles (with one-click test alerts and deduplication).
- **Resume Upload, ATS Audit & Adjacent Role Suggestions:** Upload `.pdf`, `.docx`, or paste text. Inspects formatting hazards (multi-column PDFs, DOCX tables, images, contact info in headers/footers), scores every job against your resume, and suggests adjacent roles outside your current radar.
- **ATS Tailor Studio & DOCX Export:** Pick any scraped job (or paste a custom JD) to get exact keyword matches, wording gaps, true gaps (framed as clarifying questions — no fabricated skills), bullet-by-bullet rewrites, and a clean single-column ATS-safe `.docx` export.

## Optional Configuration

- **Discord Alerts:** Create a channel webhook in Discord and paste it into **Sources & Settings → Discord Alerts**.
- **Google for Jobs (JSearch / RapidAPI):** Optionally add a RapidAPI JSearch key in **Sources & Settings** on its own separate schedule.
- **LLM Upgrade (Gemini / OpenAI):** Works 100% out-of-the-box with no API key using the built-in deterministic NLP engine; optionally copy `.env.example` to `.env` or add a Gemini/OpenAI key in **Sources & Settings** for AI-enhanced bullet rewrites and top-15 reranking.
