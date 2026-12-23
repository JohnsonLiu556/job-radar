# Job Radar

Personal job discovery, resume screening, and ATS tailoring tool built specifically for **Product Manager, Project/Program Manager, and Analyst** roles across big tech and startups.

## Quick Start

```bash
cd /Users/johnsonliu/Documents/job-radar
./run.sh
```

Then open **http://localhost:8000** in your browser.

## Features

- **Automated ATS & Career Page Scraping:** Polls public ATS JSON endpoints (Greenhouse, Lever, Ashby) every 30 minutes (configurable) and supports pasting generic company career page URLs with automatic ATS detection, JSON-LD `JobPosting` parsing, and fallback link extraction.
- **Role Filtering & Deduplication:** Filters for PM, Project/Program Manager, TPM, Product/Data/Business Analyst, and Strategy & Operations roles. Deduplicates postings and marks closed roles inactive.
- **Resume Upload & ATS Parseability Audit:** Upload PDF, DOCX, or paste plain text. Flags layout hazards (multi-column PDFs, DOCX tables, images, contact info trapped in headers/footers), missing headings, word count issues, and metric density.
- **Hybrid Matching Engine:** Works out-of-the-box with no API key (weighted skill taxonomy overlap + TF-IDF cosine similarity + title alignment + experience-year fit). Optionally configure Gemini or OpenAI keys in Settings for LLM-enhanced parsing, reranking, and rewrites.
- **ATS Tailor Studio & DOCX Export:** Pick any scraped job (or paste a custom JD) to get exact matches, wording gaps, true gaps (framed as clarifying questions — no fabricated skills), a tailored summary, bullet-by-bullet rewrites, and a clean single-column ATS-safe `.docx` download.

## Optional LLM Configuration

Copy `.env.example` to `.env` and set `GEMINI_API_KEY` or `OPENAI_API_KEY`, or configure directly inside the **Sources & Settings** tab in the UI.
