import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = Path(os.environ.get("JOB_RADAR_DB_PATH", str(DATA_DIR / "job_radar.db")))

DEFAULT_ROLE_KEYWORDS = [
    "product manager",
    "group product manager",
    "associate product manager",
    "technical product manager",
    "senior product manager",
    "staff product manager",
    "principal product manager",
    "project manager",
    "program manager",
    "technical program manager",
    "tpm",
    "product analyst",
    "data analyst",
    "business analyst",
    "operations analyst",
    "analytics",
    "business intelligence",
    "bi analyst",
    "strategy & operations",
    "strategy and operations",
    "bizops",
    "product operations",
    "product ops",
    "product lead",
    "new grad",
    "project coordinator",
    "program coordinator",
    "operations coordinator",
    "associate analyst",
    "junior analyst",
    "product operations specialist",
    "rotational",
]

DEFAULT_EXCLUDED_KEYWORDS = [
    # Finance / Accounting / Banking (off-degree for CS/HCI/PM/Analytics)
    "accountant",
    "accounting",
    "auditor",
    "bookkeeper",
    "payroll",
    "tax ",
    "treasury",
    "actuarial",
    "underwriting",
    "investment banking",
    "private equity",
    "wealth management",
    "branch ambassador",
    "bank teller",
    "loan officer",
    "mortgage",
    # Legal / Admin / HR
    "legal",
    "attorney",
    "lawyer",
    "paralegal",
    "counsel",
    "administrative assistant",
    "executive assistant",
    "receptionist",
    "people partner",
    "recruiter",
    "human resources",
    # Clinical / Medical / Wet Lab / Pharmacy
    "clinical",
    "nurse",
    "nursing",
    "physician",
    "surgeon",
    "pharmacist",
    "pharmacy",
    "dispensing technician",
    "managed care resident",
    "therapist",
    "cell therapy",
    "car-t",
    "chemist",
    "biologist",
    # Physical / Trades / Retail Security / Mechanical & CAD Hardware
    "warehouse",
    "manufacturing",
    "operator",
    "technician",
    "mechanic",
    "machinist",
    "welder",
    "electrician",
    "driver",
    "shipyard",
    "custodian",
    "assets protection",
    "loss prevention",
    "fleet advisor",
    "(cad)",
    "cad ",
    "mechanical engineer",
    "civil engineer",
    "chemical engineer",
    # PhD / Postdoc
    "postdoctoral",
    "postdoc",
    "(phd)",
]

DEFAULT_JSEARCH_QUERIES = [
    "entry level product manager OR project manager",
    "entry level data analyst OR business analyst",
    "new grad ux researcher OR solutions engineer OR software engineer",
]

RELEVANT_WHITE_COLLAR_CATEGORIES = (
    "Product Manager",
    "Program Manager",
    "Project Manager",
    "Analyst",
    "UX / Design / Research",
    "Solutions / Consulting",
    "Data / ML / AI",
    "Software / Engineering",
    "Strategy & Ops",
)

DEFAULT_SETTINGS: dict[str, str] = {
    "scrape_interval_minutes": "15",
    "auto_scrape_enabled": "true",
    "white_collar_only": "true",
    "role_keywords": json.dumps(DEFAULT_ROLE_KEYWORDS),
    "excluded_keywords": json.dumps(DEFAULT_EXCLUDED_KEYWORDS),
    "filter_to_target_roles": "false",
    "max_required_years": "0",
    "default_experience_filter": "entry",
    "us_only": "true",
    "max_job_age_days": "2",
    "discord_webhook_url": "",
    "discord_min_score": "35",
    "jsearch_api_key": os.environ.get("JSEARCH_API_KEY", ""),
    "jsearch_interval_hours": "12",
    "jsearch_queries": json.dumps(DEFAULT_JSEARCH_QUERIES),
    "llm_provider": os.environ.get("LLM_PROVIDER", "none"),
    "llm_api_key": os.environ.get("GEMINI_API_KEY") or os.environ.get("OPENAI_API_KEY") or "",
    "llm_model": os.environ.get("LLM_MODEL", ""),
}

# Verified watchlist spanning Tech, Healthcare, Oil & Energy, Finance, Aerospace & Industrial, and Consumer.
SEED_COMPANIES: list[tuple[str, str, str, str]] = [
    # (name, ats_type, slug_or_url, industry)
    ("Stripe", "greenhouse", "stripe", "Tech"),
    ("Airbnb", "greenhouse", "airbnb", "Tech"),
    ("Figma", "greenhouse", "figma", "Tech"),
    ("Coinbase", "greenhouse", "coinbase", "Tech"),
    ("Cloudflare", "greenhouse", "cloudflare", "Tech"),
    ("Databricks", "greenhouse", "databricks", "Tech"),
    ("Discord", "greenhouse", "discord", "Tech"),
    ("Dropbox", "greenhouse", "dropbox", "Tech"),
    ("Brex", "greenhouse", "brex", "Finance"),
    ("Anthropic", "greenhouse", "anthropic", "Tech"),
    ("Vercel", "greenhouse", "vercel", "Tech"),
    ("GitLab", "greenhouse", "gitlab", "Tech"),
    ("Reddit", "greenhouse", "reddit", "Tech"),
    ("Robinhood", "greenhouse", "robinhood", "Finance"),
    ("Notion", "ashby", "notion", "Tech"),
    ("Ramp", "ashby", "ramp", "Finance"),
    ("Linear", "ashby", "linear", "Tech"),
    ("OpenAI", "ashby", "openai", "Tech"),
    ("Plaid", "ashby", "plaid", "Finance"),
    ("Palantir", "lever", "palantir", "Tech"),
]

# Cross-industry expansion pack (verified live) added via one-time idempotent migration.
CROSS_INDUSTRY_COMPANIES: list[tuple[str, str, str, str]] = [
    # Oil & Energy
    ("Chevron", "workday", "https://chevron.wd5.myworkdayjobs.com/jobs", "Oil & Energy"),
    ("Fervo Energy", "greenhouse", "fervoenergy", "Oil & Energy"),
    ("Redwood Materials", "greenhouse", "redwoodmaterials", "Oil & Energy"),
    # Healthcare / Biotech / MedTech
    ("Abbott", "workday", "https://abbott.wd5.myworkdayjobs.com/abbottcareers", "Healthcare"),
    ("Cigna", "workday", "https://cigna.wd5.myworkdayjobs.com/cignacareers", "Healthcare"),
    ("Veeva", "lever", "veeva", "Healthcare"),
    ("Oscar Health", "greenhouse", "oscar", "Healthcare"),
    ("Flatiron Health", "greenhouse", "flatironhealth", "Healthcare"),
    ("Zocdoc", "greenhouse", "zocdoc", "Healthcare"),
    ("Commure", "ashby", "commure", "Healthcare"),
    ("Abridge", "ashby", "abridge", "Healthcare"),
    # Finance
    ("Capital One", "workday", "https://capitalone.wd12.myworkdayjobs.com/Capital_One", "Finance"),
    ("Affirm", "greenhouse", "affirm", "Finance"),
    ("Chime", "greenhouse", "chime", "Finance"),
    ("Block", "greenhouse", "block", "Finance"),
    # Aerospace & Industrial
    ("Relativity Space", "greenhouse", "relativity", "Aerospace & Industrial"),
    ("Samsara", "greenhouse", "samsara", "Aerospace & Industrial"),
    ("Flexport", "greenhouse", "flexport", "Aerospace & Industrial"),
    # Consumer
    ("Duolingo", "greenhouse", "duolingo", "Consumer"),
    ("Pinterest", "greenhouse", "pinterest", "Consumer"),
    ("Lyft", "greenhouse", "lyft", "Consumer"),
]

# Additional verified Big Tech, AI/SaaS startups, and Media & Gaming companies (idempotent v2 migration).
BROAD_TECH_MEDIA_COMPANIES: list[tuple[str, str, str, str]] = [
    # Big Tech / Enterprise SaaS / AI Startups
    ("Datadog", "greenhouse", "datadog", "Tech"),
    ("MongoDB", "greenhouse", "mongodb", "Tech"),
    ("Okta", "greenhouse", "okta", "Tech"),
    ("Twilio", "greenhouse", "twilio", "Tech"),
    ("Scale AI", "greenhouse", "scaleai", "Tech"),
    ("Toast", "greenhouse", "toast", "Tech"),
    ("Perplexity", "ashby", "perplexity", "Tech"),
    ("Harvey", "ashby", "harvey", "Tech"),
    ("Cohere", "ashby", "cohere", "Tech"),
    ("Snowflake", "ashby", "snowflake", "Tech"),
    # Media & Gaming
    ("Roblox", "greenhouse", "roblox", "Media & Gaming"),
    ("Riot Games", "greenhouse", "riotgames", "Media & Gaming"),
    ("Epic Games", "greenhouse", "epicgames", "Media & Gaming"),
    ("FanDuel", "greenhouse", "fanduel", "Media & Gaming"),
]

# Curated verified Fortune 500 Workday boards across all major industries (idempotent v3 migration).
FORTUNE_500_COMPANIES: list[tuple[str, str, str, str]] = [
    # Big Tech
    ("NVIDIA", "workday", "https://nvidia.wd5.myworkdayjobs.com/NVIDIAExternalCareerSite", "Tech"),
    ("Salesforce", "workday", "https://salesforce.wd12.myworkdayjobs.com/External_Career_Site", "Tech"),
    ("Adobe", "workday", "https://adobe.wd5.myworkdayjobs.com/external_experienced", "Tech"),
    ("Intel", "workday", "https://intel.wd1.myworkdayjobs.com/External", "Tech"),
    ("HP", "workday", "https://hp.wd5.myworkdayjobs.com/ExternalCareerSite", "Tech"),
    ("Workday", "workday", "https://workday.wd5.myworkdayjobs.com/Workday", "Tech"),
    # Healthcare & Pharma
    ("CVS Health", "workday", "https://cvshealth.wd1.myworkdayjobs.com/CVS_Health_Careers", "Healthcare"),
    ("Amgen", "workday", "https://amgen.wd1.myworkdayjobs.com/Careers", "Healthcare"),
    ("Merck", "workday", "https://msd.wd5.myworkdayjobs.com/SearchJobs", "Healthcare"),
    ("Bristol Myers Squibb", "workday", "https://bristolmyerssquibb.wd5.myworkdayjobs.com/BMS", "Healthcare"),
    ("Humana", "workday", "https://humana.wd5.myworkdayjobs.com/Humana_External_Career_Site", "Healthcare"),
    # Aerospace, Auto & Industrial
    ("Boeing", "workday", "https://boeing.wd1.myworkdayjobs.com/EXTERNAL_CAREERS", "Aerospace & Industrial"),
    ("General Motors", "workday", "https://generalmotors.wd5.myworkdayjobs.com/Careers_GM", "Aerospace & Industrial"),
    ("Caterpillar", "workday", "https://cat.wd5.myworkdayjobs.com/CaterpillarCareers", "Aerospace & Industrial"),
    ("3M", "workday", "https://3m.wd1.myworkdayjobs.com/Search", "Aerospace & Industrial"),
    # Finance & Payments
    ("PayPal", "workday", "https://paypal.wd1.myworkdayjobs.com/jobs", "Finance"),
    ("Mastercard", "workday", "https://mastercard.wd1.myworkdayjobs.com/CorporateCareers", "Finance"),
    # Retail & Consumer
    ("Target", "workday", "https://target.wd5.myworkdayjobs.com/targetcareers", "Consumer"),
    ("Nike", "workday", "https://nike.wd1.myworkdayjobs.com/nke", "Consumer"),
    # Media
    ("Warner Bros. Discovery", "workday", "https://warnerbros.wd5.myworkdayjobs.com/global", "Media & Gaming"),
]

# Verified Enterprise SaaS, PE-backed software, Consulting, MedTech, Defense, Telecom & SmartRecruiters boards (v7).
ENTERPRISE_PE_CONSULTING_COMPANIES: list[tuple[str, str, str, str]] = [
    # Defense / Aerospace / Industrial
    ("RTX", "workday", "https://globalhr.wd5.myworkdayjobs.com/REC_RTX_Ext_Gateway", "Aerospace & Industrial"),
    ("Bosch", "smartrecruiters", "BoschGroup", "Aerospace & Industrial"),
    ("Avery Dennison", "smartrecruiters", "AveryDennison", "Aerospace & Industrial"),
    # Consulting
    ("Booz Allen Hamilton", "workday", "https://bah.wd1.myworkdayjobs.com/BAH_Jobs", "Consulting"),
    # Finance / Credit / Data
    ("Experian", "smartrecruiters", "Experian", "Finance"),
    # MedTech / Health-Tech / Pharma
    ("IQVIA", "workday", "https://iqvia.wd1.myworkdayjobs.com/IQVIA", "Healthcare"),
    ("Illumina", "workday", "https://illumina.wd1.myworkdayjobs.com/illumina-careers", "Healthcare"),
    ("Doximity", "greenhouse", "doximity", "Healthcare"),
    # Telecom & Enterprise SaaS / PE-Backed Software
    ("T-Mobile", "workday", "https://tmobile.wd1.myworkdayjobs.com/External", "Tech"),
    ("Verizon", "workday", "https://verizon.wd12.myworkdayjobs.com/verizon-careers", "Tech"),
    ("CrowdStrike", "workday", "https://crowdstrike.wd5.myworkdayjobs.com/crowdstrikecareers", "Tech"),
    ("Western Digital", "smartrecruiters", "WesternDigital", "Tech"),
    ("Twitter / X", "smartrecruiters", "Twitter2", "Tech"),
    ("Braze", "greenhouse", "braze", "Tech"),
    ("Zscaler", "greenhouse", "zscaler", "Tech"),
    ("Elastic", "greenhouse", "elastic", "Tech"),
    ("Rubrik", "greenhouse", "rubrik", "Tech"),
    ("Qualtrics", "greenhouse", "qualtrics", "Tech"),
    ("Box", "greenhouse", "boxinc", "Tech"),
    ("Anaplan", "greenhouse", "anaplan", "Tech"),
    ("Asana", "greenhouse", "asana", "Tech"),
    ("Klaviyo", "greenhouse", "klaviyo", "Tech"),
    ("Gusto", "greenhouse", "gusto", "Tech"),
    ("Smartsheet", "greenhouse", "smartsheet", "Tech"),
    ("PagerDuty", "greenhouse", "pagerduty", "Tech"),
    ("New Relic", "greenhouse", "newrelic", "Tech"),
    ("Coupa", "lever", "coupa", "Tech"),
    ("Mixpanel", "greenhouse", "mixpanel", "Tech"),
    ("LaunchDarkly", "greenhouse", "launchdarkly", "Tech"),
    ("Airtable", "greenhouse", "airtable", "Tech"),
]


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def get_connection() -> sqlite3.Connection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH), timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    conn.execute("PRAGMA busy_timeout=15000;")
    return conn


@contextmanager
def db_session() -> Iterator[sqlite3.Connection]:
    conn = get_connection()
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    with db_session() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS companies (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                ats_type TEXT NOT NULL CHECK(ats_type IN ('greenhouse', 'lever', 'ashby', 'workday', 'smartrecruiters', 'generic')),
                slug_or_url TEXT NOT NULL UNIQUE,
                industry TEXT NOT NULL DEFAULT 'Tech',
                funding_stage TEXT NOT NULL DEFAULT 'Growth / Public',
                vc_firm TEXT NOT NULL DEFAULT '',
                enabled INTEGER NOT NULL DEFAULT 1,
                last_scraped_at TEXT,
                last_status TEXT DEFAULT 'pending',
                last_error TEXT,
                job_count INTEGER NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                external_id TEXT,
                company_id INTEGER NOT NULL,
                company_name TEXT NOT NULL,
                title TEXT NOT NULL,
                location TEXT DEFAULT '',
                remote_type TEXT DEFAULT 'unknown',
                department TEXT DEFAULT '',
                url TEXT NOT NULL,
                description_text TEXT DEFAULT '',
                posted_at TEXT,
                first_seen_at TEXT NOT NULL,
                last_seen_at TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1,
                role_category TEXT DEFAULT 'Other',
                required_years INTEGER,
                experience_level TEXT NOT NULL DEFAULT 'mid_senior',
                is_us INTEGER NOT NULL DEFAULT 1,
                notified_at TEXT,
                dedup_hash TEXT NOT NULL UNIQUE,
                FOREIGN KEY (company_id) REFERENCES companies(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_jobs_active ON jobs(is_active);
            CREATE INDEX IF NOT EXISTS idx_jobs_company ON jobs(company_id);
            CREATE INDEX IF NOT EXISTS idx_jobs_category ON jobs(role_category);

            CREATE TABLE IF NOT EXISTS resumes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                filename TEXT NOT NULL,
                raw_text TEXT NOT NULL,
                parsed_json TEXT NOT NULL,
                ats_audit_json TEXT NOT NULL,
                uploaded_at TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS job_matches (
                job_id INTEGER NOT NULL,
                resume_id INTEGER NOT NULL,
                score REAL NOT NULL DEFAULT 0,
                matched_skills_json TEXT NOT NULL DEFAULT '[]',
                missing_skills_json TEXT NOT NULL DEFAULT '[]',
                reasoning TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'new' CHECK(status IN ('new', 'saved', 'applied', 'dismissed')),
                updated_at TEXT NOT NULL,
                PRIMARY KEY (job_id, resume_id),
                FOREIGN KEY (job_id) REFERENCES jobs(id) ON DELETE CASCADE,
                FOREIGN KEY (resume_id) REFERENCES resumes(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_matches_score ON job_matches(score DESC);
            CREATE INDEX IF NOT EXISTS idx_matches_status ON job_matches(status);

            CREATE TABLE IF NOT EXISTS tailoring_reports (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id INTEGER,
                resume_id INTEGER NOT NULL,
                custom_jd_title TEXT,
                custom_jd_text TEXT,
                report_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (job_id) REFERENCES jobs(id) ON DELETE SET NULL,
                FOREIGN KEY (resume_id) REFERENCES resumes(id) ON DELETE CASCADE
            );
            """
        )

        # Migrate existing DBs lacking required_years / experience_level columns
        cols = {row[1] for row in conn.execute("PRAGMA table_info(jobs)").fetchall()}
        if "required_years" not in cols:
            conn.execute("ALTER TABLE jobs ADD COLUMN required_years INTEGER")
        if "experience_level" not in cols:
            conn.execute("ALTER TABLE jobs ADD COLUMN experience_level TEXT NOT NULL DEFAULT 'mid_senior'")
        if "is_us" not in cols:
            conn.execute("ALTER TABLE jobs ADD COLUMN is_us INTEGER NOT NULL DEFAULT 1")
        if "notified_at" not in cols:
            conn.execute("ALTER TABLE jobs ADD COLUMN notified_at TEXT")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_exp_level ON jobs(experience_level)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_us ON jobs(is_us)")

        # Seed default settings without overwriting user edits
        for key, value in DEFAULT_SETTINGS.items():
            conn.execute(
                "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                (key, value),
            )

        # Migrate existing companies table if CHECK constraint lacks 'workday' or column 'industry' is missing
        comp_ddl_row = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='companies'").fetchone()
        comp_ddl = comp_ddl_row[0] if comp_ddl_row and comp_ddl_row[0] else ""
        comp_cols = {row[1] for row in conn.execute("PRAGMA table_info(companies)").fetchall()}
        if "smartrecruiters" not in comp_ddl:
            conn.execute("PRAGMA foreign_keys=OFF;")
            conn.execute(
                """
                CREATE TABLE companies_new (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    ats_type TEXT NOT NULL CHECK(ats_type IN ('greenhouse', 'lever', 'ashby', 'workday', 'smartrecruiters', 'generic')),
                    slug_or_url TEXT NOT NULL UNIQUE,
                    industry TEXT NOT NULL DEFAULT 'Tech',
                    funding_stage TEXT NOT NULL DEFAULT 'Growth / Public',
                    vc_firm TEXT NOT NULL DEFAULT '',
                    enabled INTEGER NOT NULL DEFAULT 1,
                    last_scraped_at TEXT,
                    last_status TEXT DEFAULT 'pending',
                    last_error TEXT,
                    job_count INTEGER NOT NULL DEFAULT 0
                )
                """
            )
            ind_expr = "industry" if "industry" in comp_cols else "'Tech'"
            fs_expr = "funding_stage" if "funding_stage" in comp_cols else "'Growth / Public'"
            vc_expr = "vc_firm" if "vc_firm" in comp_cols else "''"
            conn.execute(
                f"""
                INSERT INTO companies_new (id, name, ats_type, slug_or_url, industry, funding_stage, vc_firm, enabled, last_scraped_at, last_status, last_error, job_count)
                SELECT id, name, ats_type, slug_or_url, {ind_expr}, {fs_expr}, {vc_expr}, enabled, last_scraped_at, last_status, last_error, job_count FROM companies
                """
            )
            conn.execute("DROP TABLE companies")
            conn.execute("ALTER TABLE companies_new RENAME TO companies")
            conn.execute("PRAGMA foreign_keys=ON;")
        elif "industry" not in comp_cols:
            conn.execute("ALTER TABLE companies ADD COLUMN industry TEXT NOT NULL DEFAULT 'Tech'")
        comp_cols = {row[1] for row in conn.execute("PRAGMA table_info(companies)").fetchall()}
        if "funding_stage" not in comp_cols:
            conn.execute("ALTER TABLE companies ADD COLUMN funding_stage TEXT NOT NULL DEFAULT 'Growth / Public'")
        if "vc_firm" not in comp_cols:
            conn.execute("ALTER TABLE companies ADD COLUMN vc_firm TEXT NOT NULL DEFAULT ''")

        # Auto-seed watchlist only if companies table is empty
        count = conn.execute("SELECT COUNT(*) FROM companies").fetchone()[0]
        if count == 0:
            conn.executemany(
                "INSERT OR IGNORE INTO companies (name, ats_type, slug_or_url, industry) VALUES (?, ?, ?, ?)",
                SEED_COMPANIES,
            )

        # One-time migration: switch to match-any-role mode & add cross-industry companies
        migrated_row = conn.execute("SELECT value FROM settings WHERE key = 'multi_industry_v1_migrated'").fetchone()
        if not migrated_row:
            conn.execute(
                "INSERT INTO settings (key, value) VALUES ('filter_to_target_roles', 'false') ON CONFLICT(key) DO UPDATE SET value = 'false'"
            )
            conn.executemany(
                "INSERT OR IGNORE INTO companies (name, ats_type, slug_or_url, industry) VALUES (?, ?, ?, ?)",
                CROSS_INDUSTRY_COMPANIES,
            )
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES ('multi_industry_v1_migrated', 'true')"
            )

        # One-time migration v2: add 14 Big Tech, AI/SaaS startup, and Media & Gaming companies
        v2_row = conn.execute("SELECT value FROM settings WHERE key = 'broad_tech_media_v2_migrated'").fetchone()
        if not v2_row:
            conn.executemany(
                "INSERT OR IGNORE INTO companies (name, ats_type, slug_or_url, industry) VALUES (?, ?, ?, ?)",
                BROAD_TECH_MEDIA_COMPANIES,
            )
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES ('broad_tech_media_v2_migrated', 'true')"
            )

        # One-time migration v3: add 20 verified Fortune 500 Workday boards across all industries
        v3_row = conn.execute("SELECT value FROM settings WHERE key = 'fortune500_v3_migrated'").fetchone()
        if not v3_row:
            conn.executemany(
                "INSERT OR IGNORE INTO companies (name, ats_type, slug_or_url, industry) VALUES (?, ?, ?, ?)",
                FORTUNE_500_COMPANIES,
            )
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES ('fortune500_v3_migrated', 'true')"
            )

        # One-time migration v4: merge expanded off-degree excluded keywords (accounting, legal, clinical, trades, PhD)
        v4_row = conn.execute("SELECT value FROM settings WHERE key = 'excluded_keywords_v4_migrated'").fetchone()
        if not v4_row:
            cur_row = conn.execute("SELECT value FROM settings WHERE key = 'excluded_keywords'").fetchone()
            try:
                existing_excl = json.loads(cur_row[0]) if cur_row else []
            except json.JSONDecodeError:
                existing_excl = []
            merged = list(existing_excl)
            seen_lower = {k.strip().lower() for k in merged}
            for kw in DEFAULT_EXCLUDED_KEYWORDS:
                if kw.lower() not in seen_lower:
                    merged.append(kw)
                    seen_lower.add(kw.lower())
            conn.execute(
                "INSERT INTO settings (key, value) VALUES ('excluded_keywords', ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (json.dumps(merged),),
            )
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES ('excluded_keywords_v4_migrated', 'true')"
            )

        # One-time migration v5: enable 15-minute auto-scraping by default
        v5_row = conn.execute("SELECT value FROM settings WHERE key = 'auto_scrape_15m_v5_migrated'").fetchone()
        if not v5_row:
            conn.execute(
                "INSERT INTO settings (key, value) VALUES ('scrape_interval_minutes', '15') ON CONFLICT(key) DO UPDATE SET value = '15'"
            )
            conn.execute(
                "INSERT INTO settings (key, value) VALUES ('auto_scrape_enabled', 'true') ON CONFLICT(key) DO UPDATE SET value = 'true'"
            )
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES ('auto_scrape_15m_v5_migrated', 'true')"
            )

        # One-time migration v6: enforce white-collar relevant categories allowlist & min Discord score 35%
        v6_row = conn.execute("SELECT value FROM settings WHERE key = 'white_collar_v6_migrated'").fetchone()
        if not v6_row:
            conn.execute(
                "INSERT INTO settings (key, value) VALUES ('white_collar_only', 'true') ON CONFLICT(key) DO UPDATE SET value = 'true'"
            )
            cur_min = conn.execute("SELECT value FROM settings WHERE key = 'discord_min_score'").fetchone()
            if not cur_min or int(cur_min[0] or 0) < 35:
                conn.execute(
                    "INSERT INTO settings (key, value) VALUES ('discord_min_score', '35') ON CONFLICT(key) DO UPDATE SET value = '35'"
                )
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES ('white_collar_v6_migrated', 'true')"
            )

        # One-time migration v7: add 30 verified Enterprise SaaS, PE-backed software, Consulting, MedTech, Defense, Telecom & SmartRecruiters boards
        v7_row = conn.execute("SELECT value FROM settings WHERE key = 'enterprise_pe_consulting_v7_migrated'").fetchone()
        if not v7_row:
            conn.executemany(
                "INSERT OR IGNORE INTO companies (name, ats_type, slug_or_url, industry) VALUES (?, ?, ?, ?)",
                ENTERPRISE_PE_CONSULTING_COMPANIES,
            )
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES ('enterprise_pe_consulting_v7_migrated', 'true')"
            )

        # One-time migration v8: add Simplify New-Grad Positions feed & Y Combinator public jobs feed
        v8_row = conn.execute("SELECT value FROM settings WHERE key = 'simplify_yc_v8_migrated'").fetchone()
        if not v8_row:
            conn.executemany(
                "INSERT OR IGNORE INTO companies (name, ats_type, slug_or_url, industry, funding_stage) VALUES (?, ?, ?, ?, ?)",
                [
                    ("Simplify New-Grad Feed", "generic", "simplify://new-grad-positions", "Tech", "Growth / Public"),
                    ("Y Combinator Jobs", "generic", "yc://ycombinator-jobs", "Tech", "Startup"),
                ],
            )
            conn.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES ('simplify_yc_v8_migrated', 'true')"
            )

        cls_row = conn.execute("SELECT value FROM settings WHERE key = 'classifier_version'").fetchone()
        need_backfill = (cls_row is None) or (cls_row[0] != "7")

    if need_backfill:
        backfill_job_experience_levels()
        set_settings({"classifier_version": "7"})


def backfill_job_experience_levels() -> int:
    """Re-classify experience_level, required_years, and is_us for all jobs in the database."""
    from app.services.skills import classify_experience_level, is_us_location

    with db_session() as conn:
        rows = conn.execute("SELECT id, title, location, description_text FROM jobs").fetchall()
        updates: list[tuple[str, int | None, int, int]] = []
        for r in rows:
            desc = r["description_text"] or ""
            exp_level, req_years = classify_experience_level(r["title"], desc)
            us_flag = 1 if is_us_location(r["location"] or "", r["title"], desc) else 0
            updates.append((exp_level, req_years, us_flag, r["id"]))
        if updates:
            conn.executemany(
                "UPDATE jobs SET experience_level = ?, required_years = ?, is_us = ? WHERE id = ?",
                updates,
            )
    return len(updates)


def get_setting(key: str, default: str = "") -> str:
    with db_session() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default


def get_all_settings() -> dict[str, Any]:
    with db_session() as conn:
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
    raw = {r["key"]: r["value"] for r in rows}
    try:
        role_keywords = json.loads(raw.get("role_keywords", "[]"))
    except json.JSONDecodeError:
        role_keywords = DEFAULT_ROLE_KEYWORDS
    try:
        excluded_keywords = json.loads(raw.get("excluded_keywords", json.dumps(DEFAULT_EXCLUDED_KEYWORDS)))
    except json.JSONDecodeError:
        excluded_keywords = DEFAULT_EXCLUDED_KEYWORDS
    try:
        jsearch_queries = json.loads(raw.get("jsearch_queries", json.dumps(DEFAULT_JSEARCH_QUERIES)))
    except json.JSONDecodeError:
        jsearch_queries = DEFAULT_JSEARCH_QUERIES
    return {
        "scrape_interval_minutes": int(raw.get("scrape_interval_minutes", "15") or 15),
        "auto_scrape_enabled": raw.get("auto_scrape_enabled", "true").lower() == "true",
        "white_collar_only": raw.get("white_collar_only", "true").lower() == "true",
        "role_keywords": role_keywords,
        "excluded_keywords": excluded_keywords,
        "filter_to_target_roles": raw.get("filter_to_target_roles", "true").lower() == "true",
        "max_required_years": int(raw.get("max_required_years", "0") or 0),
        "default_experience_filter": raw.get("default_experience_filter", "entry"),
        "us_only": raw.get("us_only", "true").lower() == "true",
        "max_job_age_days": int(raw.get("max_job_age_days", "2") if raw.get("max_job_age_days", "") != "" else 2),
        "discord_webhook_url": raw.get("discord_webhook_url", ""),
        "discord_min_score": int(raw.get("discord_min_score", "0") or 0),
        "jsearch_api_key": raw.get("jsearch_api_key", ""),
        "jsearch_interval_hours": int(raw.get("jsearch_interval_hours", "12") or 12),
        "jsearch_queries": jsearch_queries,
        "llm_provider": raw.get("llm_provider", "none"),
        "llm_api_key": raw.get("llm_api_key", ""),
        "llm_model": raw.get("llm_model", ""),
    }


def set_settings(updates: dict[str, Any]) -> None:
    with db_session() as conn:
        for key, value in updates.items():
            if isinstance(value, (list, dict)):
                str_val = json.dumps(value)
            elif isinstance(value, bool):
                str_val = "true" if value else "false"
            else:
                str_val = str(value)
            conn.execute(
                """
                INSERT INTO settings (key, value) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, str_val),
            )
