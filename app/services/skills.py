from __future__ import annotations

import re

# Curated PM / Project / Program Manager / Analyst skill taxonomy.
# Maps canonical display name -> list of lowercase aliases/regexes (word-boundary matched).
SKILL_TAXONOMY: dict[str, list[str]] = {
    # Product & Strategy
    "Product Strategy": ["product strategy", "product vision", "strategic planning"],
    "Product Roadmap": ["roadmap", "roadmapping", "product roadmap"],
    "PRDs & Specs": ["prd", "prds", "product requirements", "functional specs", "technical specs"],
    "Product Discovery": ["product discovery", "user discovery", "customer discovery", "opportunity sizing"],
    "Go-to-Market (GTM)": ["go-to-market", "gtm", "product launch", "launch strategy"],
    "Pricing & Monetization": ["pricing", "monetization", "packaging", "subscription"],
    "Competitive Analysis": ["competitive analysis", "market research", "market analysis", "benchmarking"],
    "OKRs & KPIs": ["okr", "okrs", "kpi", "kpis", "north star metric", "success metrics"],
    "Growth & Retention": ["user growth", "activation", "retention", "churn", "conversion funnel", "growth"],
    "0-to-1 Product": ["0-to-1", "0 to 1", "zero to one", "greenfield"],
    "B2B SaaS": ["b2b", "saas", "enterprise software"],
    "B2C / Consumer": ["b2c", "consumer product", "marketplace"],
    "PLG": ["product-led growth", "plg", "self-serve"],
    "AI / ML Products": ["machine learning", "ai product", "llm", "generative ai", "genai", "ml model", "nlp"],
    "APIs & Platforms": ["api", "apis", "sdk", "platform product", "developer experience", "webhooks"],
    "FinTech / Payments": ["payments", "fintech", "billing", "risk management", "compliance", "fraud"],
    "UX / User Research": ["user research", "usability testing", "wireframing", "figma", "prototyping", "ux", "ui/ux"],
    # Project & Program Management
    "Agile / Scrum": ["agile", "scrum", "kanban", "sprint planning", "backlog grooming", "backlog"],
    "Stakeholder Management": ["stakeholder management", "stakeholder alignment", "cross-functional", "executive communication"],
    "Program Management": ["program management", "portfolio management", "dependency management", "workstream"],
    "Project Management": ["project management", "project plan", "milestones", "deliverables", "scope management", "timeline"],
    "Risk Management": ["risk management", "risk mitigation", "raid log", "escalation", "issue tracking"],
    "Change Management": ["change management", "rollout plan", "adoption", "process improvement"],
    "Resource Planning": ["resource allocation", "capacity planning", "budgeting", "forecasting", "headcount"],
    "Jira / Linear / Asana": ["jira", "linear", "asana", "confluence", "monday.com", "smartsheet", "notion", "trello"],
    "PMP / PRINCE2": ["pmp", "prince2", "csm", "certified scrum"],
    "SDLC": ["sdlc", "software development lifecycle", "release management", "ci/cd"],
    # Analytics & Technical
    "SQL": ["sql", "postgres", "postgresql", "mysql", "bigquery", "snowflake", "redshift", "presto", "trino"],
    "Python": ["python", "pandas", "numpy", "scikit-learn", "jupyter"],
    "R": ["r programming", "rstudio", "tidyverse"],
    "Excel / Sheets": ["excel", "google sheets", "pivot tables", "vlookup", "financial modeling", "spreadsheet"],
    "Tableau": ["tableau"],
    "Looker": ["looker", "lookml"],
    "Power BI": ["power bi", "powerbi"],
    "Amplitude / Mixpanel": ["amplitude", "mixpanel", "heap", "pendo", "posthog", "google analytics", "ga4"],
    "dbt": ["dbt", "data modeling", "etl", "elt", "data pipeline", "airflow"],
    "A/B Testing": ["a/b testing", "ab testing", "experimentation", "multivariate", "hypothesis testing", "statistical significance"],
    "Statistics": ["statistics", "regression", "forecasting", "causal inference", "cohort analysis", "bayesian"],
    "Data Visualization": ["data visualization", "dashboarding", "dashboards", "reporting", "bi reporting"],
    "Cloud (AWS/GCP/Azure)": ["aws", "gcp", "google cloud", "azure", "cloud infrastructure"],
    "Salesforce / CRM": ["salesforce", "hubspot", "zendesk", "crm"],
    "Executive Storytelling": ["executive presentation", "board deck", "storytelling", "written communication", "presentation skills"],
    "Vendor Management": ["vendor management", "procurement", "third-party", "contract negotiation"],
    "Operations & BizOps": ["bizops", "business operations", "operating model", "operational excellence", "workflow automation"],
    # Cross-industry & Technical / CS / HCI / Domain Skills
    "UX Research": ["ux research", "user researcher", "qualitative research", "quantitative research", "surveys", "user interviews"],
    "Usability Testing": ["usability testing", "usability study", "task completion", "hci", "human-computer interaction"],
    "Flutter / Mobile": ["flutter", "dart", "react native", "ios", "android", "mobile app"],
    "Web APIs / Flask": ["flask", "django", "fastapi", "rest api", "restful", "backend"],
    "PyTorch / Deep Learning": ["pytorch", "tensorflow", "deep learning", "neural network", "benchmarking", "open-source"],
    "Git / GitHub": ["git", "github", "version control", "code review"],
    "Data Cleaning & QA": ["data cleaning", "data validation", "data accuracy", "data quality", "quality assurance", "qa"],
    "Customer Operations": ["customer support", "customer success", "client facing", "client-facing", "scheduling", "onboarding", "service delivery"],
    "Healthcare / Clinical": ["healthcare", "clinical", "patient", "hipaa", "ehr", "emr", "biotech", "medical", "pharma", "life sciences", "oncology", "medtech"],
    "Energy / Oil & Gas": ["oil & gas", "oil and gas", "petroleum", "energy", "refining", "geothermal", "grid", "renewable", "battery", "subsurface", "drilling", "upstream", "downstream"],
    "Supply Chain / Logistics": ["supply chain", "logistics", "inventory", "freight", "procurement", "manufacturing", "operations planning"],
    "Financial Analysis": ["financial analysis", "fp&a", "forecasting", "accounting", "underwriting", "risk modeling", "credit risk", "audit"],
    "Solutions / Consulting": ["solutions engineer", "implementation", "consulting", "technical consultant", "customer engineer", "forward deployed", "client delivery"],
}

# Semantic alias hints so tailor studio can flag "wording gaps" (related terms already on resume)
RELATED_TERM_CLUSTERS: list[set[str]] = [
    {"Product Roadmap", "PRDs & Specs", "Product Strategy"},
    {"OKRs & KPIs", "Growth & Retention", "Data Visualization"},
    {"A/B Testing", "Statistics", "Amplitude / Mixpanel"},
    {"SQL", "dbt", "Tableau", "Looker", "Power BI"},
    {"Agile / Scrum", "Jira / Linear / Asana", "SDLC"},
    {"Program Management", "Project Management", "Risk Management", "Resource Planning"},
    {"Stakeholder Management", "Executive Storytelling", "Change Management"},
    {"Go-to-Market (GTM)", "Pricing & Monetization", "Competitive Analysis"},
]

ACTION_VERBS = {
    "accelerated", "achieved", "aligned", "analyzed", "architected", "automated", "built",
    "championed", "collaborated", "conducted", "coordinated", "created", "defined", "delivered",
    "deployed", "designed", "developed", "directed", "drove", "enabled", "engineered", "established",
    "executed", "expanded", "facilitated", "forecasted", "generated", "grew", "identified",
    "implemented", "improved", "increased", "initiated", "launched", "led", "managed", "mapped",
    "mentored", "migrated", "modeled", "negotiated", "optimized", "orchestrated", "oversaw",
    "partnered", "piloted", "planned", "prioritized", "produced", "quantified", "reduced",
    "redesigned", "resolved", "scaled", "shipped", "simplified", "spearheaded", "standardized",
    "streamlined", "structured", "synthesized", "tracked", "transformed", "translated", "validated",
}

STOPWORDS = {
    "a", "an", "and", "are", "as", "at", "be", "been", "being", "but", "by", "can", "could",
    "did", "do", "does", "during", "each", "for", "from", "had", "has", "have", "having", "he",
    "her", "here", "hers", "him", "his", "how", "i", "if", "in", "into", "is", "it", "its",
    "just", "may", "me", "more", "most", "my", "no", "not", "of", "on", "once", "only", "or",
    "other", "our", "out", "over", "own", "per", "same", "she", "should", "so", "some", "such",
    "than", "that", "the", "their", "them", "then", "there", "these", "they", "this", "those",
    "through", "to", "too", "under", "until", "up", "us", "very", "was", "we", "were", "what",
    "when", "where", "which", "while", "who", "will", "with", "within", "without", "would", "you",
    "your", "able", "about", "across", "also", "apply", "based", "strong", "work", "working",
    "role", "team", "teams", "company", "experience", "years", "year", "including", "skills",
    "ability", "preferred", "required", "plus", "minimum", "new", "make", "help", "support",
    "using", "used", "well", "great", "good", "must", "need", "needs", "join", "build", "drive",
    "looking", "candidate", "position", "job", "opportunity", "benefits", "equal", "employer",
}


def _compile_patterns() -> dict[str, list[re.Pattern[str]]]:
    compiled: dict[str, list[re.Pattern[str]]] = {}
    for canonical, aliases in SKILL_TAXONOMY.items():
        patterns: list[re.Pattern[str]] = []
        for alias in aliases:
            esc = re.escape(alias)
            if len(alias) <= 3 and alias.isalpha():
                patterns.append(re.compile(rf"(?<![a-zA-Z0-9]){esc}(?![a-zA-Z0-9])", re.I))
            else:
                patterns.append(re.compile(rf"(?<![a-zA-Z0-9]){esc}(?![a-zA-Z0-9])", re.I))
        compiled[canonical] = patterns
    return compiled


_COMPILED_TAXONOMY = _compile_patterns()


def extract_skills(text: str) -> list[str]:
    """Extract canonical PM/Project/Analyst skills present in text, preserving taxonomy order."""
    if not text:
        return []
    found: list[str] = []
    for canonical, patterns in _COMPILED_TAXONOMY.items():
        for pat in patterns:
            if pat.search(text):
                found.append(canonical)
                break
    return found


# Patterns that indicate a year count is NOT a work-experience requirement (e.g., "4-year degree", "10+ years in business")
_NON_EXPERIENCE_PREFIX_RE = re.compile(
    r"(?:bachelor'?s?|master'?s?|undergraduate|college|university|four|4|2|two|three|3)\s*[-–]?\s*$",
    re.I,
)
_NON_EXPERIENCE_SUFFIX_RE = re.compile(
    r"^\s*(?:degree|diploma|bachelor|master|phd|school|college|program|contract|of age|old|ago|in business|history|founded|fiscal|calendar|per year|each year|a year|anniversary|warranty|lease|bond|term|commitment)",
    re.I,
)

# Explicit entry-level year range: e.g., "0-1 years", "0–2 yrs", "0 to 1 year", "0+ years"
_ZERO_YEARS_RE = re.compile(
    r"(?<![a-zA-Z0-9])0\s*(?:[-–—]|to|\+)\s*(?:[123]\s*)?(?:years?|yrs?)\b",
    re.I,
)

# Broad work-experience requirement patterns catching phrasing with or without the literal word "experience"
_YEARS_REQ_PATTERNS: list[re.Pattern[str]] = [
    # "at least 2 years", "minimum of 1 year", "minimum 3+ yrs"
    re.compile(r"\b(?:at\s+least|minimum\s+of|minimum|min\.?)\s+(\d{1,2})\s*(?:\+|plus)?\s*(?:[-–—to]+\s*\d{1,2}\s*)?(?:years?|yrs?)\b", re.I),
    # "2+ years", "3-5 years", "1 to 3 years", "1 or more years"
    re.compile(r"(?<![\d/.-])(\d{1,2})\s*(?:\+|plus|or\s+more)\s*(?:years?|yrs?)\b", re.I),
    re.compile(r"(?<![\d/.-])(\d{1,2})\s*(?:[-–—]|to)\s*(\d{1,2})\s*(?:\+\s*)?(?:years?|yrs?)\s+(?:of\s+)?(?:[a-zA-Z]+\s+){0,3}(?:experience|background|track\s+record|in\b|working|building|leading|managing|analyzing|developing|product|project|program|analytics|data|engineering|consulting|operations|finance|strategy|bizops|relevant|related|industry|professional|hands-?on)", re.I),
    re.compile(r"(?<![\d/.-])(\d{1,2})\s*(?:years?|yrs?)\s+(?:of\s+)?(?:[a-zA-Z]+\s+){0,3}(?:experience|background|track\s+record|hands-?on|relevant|related|industry|professional|product|project|program|analytics|data|sql|python|saas|b2b|startup|tech|consulting|operations|management|working|building|leading|managing)", re.I),
    # "1-3 years" or "2+ yrs" standalone inside bulleted qualification lines
    re.compile(r"(?:^|[\n•\-*]\s*)(?:.*?\b)?(\d{1,2})\s*[-–—]\s*\d{1,2}\s*(?:years?|yrs?)\b", re.I),
]

_SENIOR_MID_TITLE_RE = re.compile(
    r"(?:\b(?:senior|sr\.?|staff|principal|lead|director|vp|vice\s+president|head\s+of|group|architect|distinguished|executive|chief|experienced|seasoned|mid[\s-]*level|superintendent|counsel|territory\s+manager|regional\s+account\s+manager|account\s+manager|relationship\s+manager|dealer\s+success\s+manager|business\s+manager|investment\s+banking|manager\s+ii|analyst\s+ii|ii|iii|iv|v|l[4-9]|level\s*[2-9])\b|,\s*mid\b|\b(?:engineer|analyst|manager|scientist|developer|designer|specialist|consultant|architect)\s+[2-9]\b|\bmanager,\s+(?!new\s+grad))",
    re.I,
)

_INTERN_TITLE_RE = re.compile(r"\b(?:intern|internship|co-?op)\b", re.I)
_INTERN_PROGRAM_RE = re.compile(r"\b(?:intern\s+program|internship\s+program|university\s+recruiting|campus\s+recruiting|early\s+career\s+recruiting)\b", re.I)

_ENTRY_TITLE_RE = re.compile(
    r"\b(?:new\s*grad(?:uate)?|university\s*grad(?:uate)?|recent\s*grad(?:uate)?|college\s*grad(?:uate)?|entry[\s-]*level|associate\s+product\s+manager|apm|junior|jr\.?|early\s*career|rotational|graduate\s+program|campus|level\s*1|analyst\s*i|coordinator|new\s*grad\s+accelerator)\b",
    re.I,
)

_ENTRY_JD_RE = re.compile(
    r"\b(?:new\s*grad(?:uate)?|university\s*grad(?:uate)?|recent\s*grad(?:uate)?|college\s*grad(?:uate)?|entry[\s-]*level|no\s+prior\s+experience|early[\s-]*career|graduating\s+(?:in\s+)?202\d|class\s+of\s+202\d|0\s*[-–—to]+\s*[12]\s*(?:years?|yrs?))\b",
    re.I,
)

_IMPLICIT_MID_SENIOR_JD_RE = re.compile(
    r"\b(?:"
    r"proven\s+track\s+record|proven\s+record\s+of|a\s+track\s+record\s+of|track\s+record\s+(?:of\s+)?(?:shipping|leading|launching|owning|driving|scaling|moving|delivering|building)|"
    r"have\s+shipped|previously\s+shipped|having\s+shipped|shipped\s+(?:complex|internal|platform|infrastructure|production|0[\s-]*to[\s-]*1|multiple)\s+(?:product|system|feature)|"
    r"extensive\s+experience|deep\s+experience|deeply\s+technical|seasoned\s+(?:product|project|program|data|business|analytics)|significant\s+experience|"
    r"prior\s+product\s+management\s+experience|prior\s+experience\s+(?:as\s+a|leading|managing|owning|building|analyzing)|"
    r"experience\s+(?:building|leading|managing|owning|scaling|analyzing|operating\s+across|working\s+with\s+(?:executive|senior|salesforce))|"
    r"multi[\s-]*year\s+experience|(?:several|multiple|many|a\s+few|two|three|four|five|six|seven|eight|ten)\+?\s+years?\s+(?:of|in|working|building|leading|managing|supporting|developing|designing|analyzing)\b|"
    r"years\s+of\s+(?:progressive|proven|hands-?on|relevant|direct)\s+experience|"
    r"you\s+have\s+(?:previously|already)\s+(?:led|managed|owned|shipped)|"
    r"own\s+(?:the\s+|[\w'’]+\s+){0,3}(?:roadmap|product\s+strategy|strategy|vision|direction)|"
    r"advise\s+(?:senior|executive)\s+leaders?|speak\s+with\s+mastery|"
    r"team['’]s\s+first\s+(?:tpm|pm|product\s+manager|program\s+manager|analyst)|"
    r"zero[\s-]*to[\s-]*one\s+product\s+development|"
    r"exec(?:utive)?[\s-]*level|senior[\s-]*level|experienced\s+(?:product|project|program|data|business|analytics)"
    r")\b",
    re.I,
)


def extract_years_experience(text: str) -> int | None:
    """Extract minimum required years of work experience from a JD.

    Returns 0 if an explicit entry-level range like '0-1 years' / '0-2 years' is stated,
    a positive integer for required years (1+), or None if no work-experience year count is found.
    """
    if not text:
        return None

    # Normalize bracketed/parenthesized counts like "[2+] years", "(3+) years", "[1-3] years"
    text = re.sub(r"[\[\(]\s*(\d{1,2}\s*(?:\+|[-–—]\s*\d{1,2})?)\s*[\]\)]", r"\1", text)

    has_zero_range = False
    for zm in _ZERO_YEARS_RE.finditer(text):
        after = text[zm.end():zm.end() + 45]
        if not _NON_EXPERIENCE_SUFFIX_RE.search(after):
            has_zero_range = True
            break

    nums: list[int] = []
    for pat in _YEARS_REQ_PATTERNS:
        for m in pat.finditer(text):
            raw_num = m.group(1)
            if not raw_num:
                continue
            val = int(raw_num)
            if val <= 0 or val > 20:
                continue
            before = text[max(0, m.start() - 25):m.start()].split("\n")[-1]
            after = text[m.end():m.end() + 45].split("\n")[0]
            match_str = m.group(0).lower()
            # Filter out "4-year degree", "4 year bachelor's", "years in business", "fiscal year", etc.
            # Never skip if the matched phrase itself explicitly says "experience".
            if "experience" not in match_str:
                if re.search(r"\b(?:bachelor|master|undergraduate|degree|diploma|school|college|university)\b", after, re.I):
                    continue
                if re.search(r"\b(?:bachelor|master|four|4)\s*[-–]?\s*$", before, re.I) and "degree" in after.lower():
                    continue
                if _NON_EXPERIENCE_SUFFIX_RE.search(after):
                    continue
                if val == 4 and re.search(r"\b4[\s-]*year\s+(?:degree|college|university|bachelor)", text[max(0, m.start() - 5):m.end() + 30].split("\n")[0], re.I):
                    continue
            if "in business" in match_str or "history" in after.lower()[:20] or "for over" in before.lower():
                continue
            # Ignore phrases like "over the past 3 years" or "next 2 years"
            if re.search(r"\b(?:past|last|next|coming|previous|within\s+the)\s+$", before, re.I):
                continue
            nums.append(val)

    if has_zero_range:
        # If the JD explicitly allows 0 years (e.g., "0-2 years"), treat as 0 unless a higher mandatory min exists?
        # Prefer 0 since explicit 0-X ranges are entry-level postings.
        return 0
    return min(nums) if nums else None


def classify_experience_level(title: str, description: str = "") -> tuple[str, int | None]:
    """Classify a job into ('new_grad' | 'intern' | 'entry_unspecified' | 'mid_senior', required_years)."""
    t = (title or "").strip()
    d = description or ""
    req_years = extract_years_experience(d)

    # Rule 1: Any explicit 1+ year requirement is mid/senior relative to a 0-yr new grad filter.
    if req_years is not None and req_years >= 1:
        return "mid_senior", req_years

    # Rule 2: Senior / mid-level title keywords.
    if _SENIOR_MID_TITLE_RE.search(t):
        return "mid_senior", req_years

    # Rule 3: Internships (excluding roles that manage the intern program).
    if _INTERN_TITLE_RE.search(t) and not _INTERN_PROGRAM_RE.search(t):
        return "intern", 0

    # Rule 4: Explicit new-grad / entry-level / APM / junior / coordinator titles or JD phrasing.
    if _ENTRY_TITLE_RE.search(t) or _ENTRY_JD_RE.search(d):
        return "new_grad", 0

    # Strict guard: never assume a role with an empty/unfetched description requires 0 years of experience.
    if len(d.strip()) < 80:
        return "mid_senior", None

    # Rule 5: Implicit mid/senior wording even when no year count is stated.
    if _IMPLICIT_MID_SENIOR_JD_RE.search(d):
        return "mid_senior", req_years

    return "entry_unspecified", 0


# ---------------------------------------------------------------------------
# US Location Classifier
# ---------------------------------------------------------------------------

_US_EXPLICIT_RE = re.compile(
    r"(?:\bUnited\s+States(?:\s+of\s+America)?\b|\bU\.S\.A?\.?\b|\bUSA\b|\bUS\s+Remote\b|\bRemote[\s\-–—]+US\b|\bRemote\s*\(US\)|\bUS\s+Government\b|(?<![a-zA-Z])US(?![a-zA-Z]))",
)

# Case-sensitive 2-letter US state abbreviations following a comma/space/dash/paren
_US_STATE_CODE_RE = re.compile(
    r"(?:,\s*|[\s\-–—/|(])(?:AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY|DC)(?:\b|$)"
)

_US_STATE_NAME_RE = re.compile(
    r"\b(?:"
    r"Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Georgia|"
    r"Hawaii|Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|"
    r"Michigan|Minnesota|Mississippi|Missouri|Montana|Nebraska|Nevada|New\s+Hampshire|New\s+Jersey|"
    r"New\s+Mexico|New\s+York|North\s+Carolina|North\s+Dakota|Ohio|Oklahoma|Oregon|Pennsylvania|"
    r"Rhode\s+Island|South\s+Carolina|South\s+Dakota|Tennessee|Texas|Utah|Vermont|Virginia|"
    r"Washington|West\s+Virginia|Wisconsin|Wyoming|District\s+of\s+Columbia|Puerto\s+Rico"
    r")\b",
    re.I,
)

_US_CITY_RE = re.compile(
    r"\b(?:"
    r"San\s+Francisco|SF\s+Bay|Bay\s+Area|Silicon\s+Valley|New[\s-]York|NYC|Manhattan|Brooklyn|"
    r"Seattle|Austin|Boston|Cambridge,?\s*MA|Chicago|Los\s+Angeles|Santa\s+Monica|Culver\s+City|"
    r"Mountain\s+View|Palo\s+Alto|Menlo\s+Park|Sunnyvale|San\s+Jose|Cupertino|Redwood\s+City|San\s+Mateo|Oakland|Berkeley|"
    r"Washington,?\s*D\.?C\.?|District\s+of\s+Columbia|Arlington,?\s*VA|Reston|McLean|Tysons|"
    r"Denver|Boulder|Atlanta|Miami|Dallas|Houston|Raleigh|Durham|Charlotte|Philadelphia|Pittsburgh|"
    r"Minneapolis|Portland,?\s*OR|Phoenix|Scottsdale|San\s+Diego|Salt\s+Lake\s+City|Lehi|Nashville|"
    r"Detroit|Rochester,?\s*NY|Bellevue|Redmond|Kirkland|Jersey\s+City|Hoboken|Newark,?\s*NJ"
    r")\b",
    re.I,
)

_NON_US_RE = re.compile(
    r"\b(?:"
    r"UK|U\.K\.|United\s+Kingdom|England|Scotland|Wales|London|Manchester|Edinburgh|Bristol|"
    r"Ireland|Dublin|Cork|"
    r"Germany|Berlin|Munich|Hamburg|Frankfurt|"
    r"France|Paris|Lyon|"
    r"Netherlands|Amsterdam|Rotterdam|Eindhoven|"
    r"Spain|Madrid|Barcelona|Valencia|"
    r"Portugal|Lisbon|Porto|"
    r"Italy|Milan|Rome|"
    r"Serbia|Belgrade|Novi\s+Sad|"
    r"Poland|Warsaw|Krakow|Wroclaw|"
    r"Sweden|Stockholm|Gothenburg|"
    r"Norway|Oslo|Denmark|Copenhagen|Finland|Helsinki|"
    r"Switzerland|Zurich|Geneva|Basel|Austria|Vienna|Belgium|Brussels|"
    r"Romania|Bucharest|Czech|Prague|Hungary|Budapest|Ukraine|Kyiv|Greece|Athens|Estonia|Tallinn|"
    r"Canada|Toronto|Vancouver|Montreal|Ottawa|Calgary|Waterloo|British\s+Columbia|Ontario|Quebec|"
    r"Mexico|Mexico\s+City|Guadalajara|Monterrey|"
    r"Brazil|São\s+Paulo|Sao\s+Paulo|Rio\s+de\s+Janeiro|Argentina|Buenos\s+Aires|Colombia|Bogota|Chile|Santiago|"
    r"Peru|Lima|Costa\s+Rica|Ecuador|Uruguay|Panama|"
    r"LATAM|EMEA|APAC|APJ|Europe|European\s+Union|EU\b|"
    r"Singapore|Japan|Tokyo|Osaka|Korea|Seoul|Taiwan|Taipei|Hong\s+Kong|"
    r"China|Beijing|Shanghai|Shenzhen|"
    r"India|Bengaluru|Bangalore|Hyderabad|Mumbai|Pune|Gurgaon|Delhi|Noida|Chennai|"
    r"Australia|Sydney|Melbourne|Brisbane|New\s+Zealand|Auckland|"
    r"Philippines|Manila|Vietnam|Ho\s+Chi\s+Minh|Indonesia|Jakarta|Malaysia|Kuala\s+Lumpur|Thailand|Bangkok|"
    r"Pakistan|Bangladesh|Sri\s+Lanka|"
    r"Israel|Tel\s+Aviv|Turkey|Istanbul|Egypt|Cairo|Kenya|Morocco|UAE|Dubai|Abu\s+Dhabi|Saudi\s+Arabia|South\s+Africa|Cape\s+Town|Nigeria|Lagos"
    r")\b",
    re.I,
)

# Case-sensitive foreign country/region abbreviations after comma (e.g., "Lisbon, PT", "Dublin, IE", "Toronto, ON")
_NON_US_CODE_RE = re.compile(r",\s*(?:PT|GB|UK|IE|DE|FR|NL|ES|IT|RS|PL|SE|NO|DK|FI|CH|AT|BE|SG|JP|KR|AU|NZ|BR|MX|PE|CR|EC|UY|PA|TR|EG|ON|BC|QC|AB)\b")

_GENERIC_LOC_RE = re.compile(
    r"^\s*(?:in[\s-]*office|on[\s-]*site|remote|hybrid|anywhere|global|worldwide|flexible|tbd|various|multiple|\d+\s+locations?)?\s*$",
    re.I,
)

_DESC_US_RE = re.compile(r"\b(?:United\s+States|authorized\s+to\s+work\s+in\s+the\s+U\.?S\.?|U\.?S\.?\s+work\s+authorization|\$\s?\d{2,3},\d{3}|\bUSD\b)\b", re.I)
_DESC_NON_US_RE = re.compile(r"\b(?:United\s+Kingdom|right\s+to\s+work\s+in\s+the\s+UK|£\s?\d{2,3},\d{3}|€\s?\d{2,3},\d{3}|\bGBP\b|\bEUR\b|\bSGD\b|\bCAD\b|\bAUD\b|\bPEN\b)\b", re.I)


def _has_us_signal(text: str) -> bool:
    if not text:
        return False
    return bool(_US_EXPLICIT_RE.search(text) or _US_STATE_CODE_RE.search(text) or _US_STATE_NAME_RE.search(text) or _US_CITY_RE.search(text))


def _has_non_us_signal(text: str) -> bool:
    if not text:
        return False
    return bool(_NON_US_RE.search(text) or _NON_US_CODE_RE.search(text))


def is_us_location(location: str, title: str = "", description: str = "") -> bool:
    """Strict US-allowlist classifier.

    Returns True only if the job has a positive US location signal (including multi-location roles
    that list a US office), or a generic location ('Remote', 'In-Office', '2 Locations') backed by
    positive US signals in the title or description. Unrecognized locations default to False.
    """
    loc = (location or "").strip()
    ttl = (title or "").strip()

    # 1. Split multi-location strings (e.g., "San Francisco, CA | London, UK") so each office is checked cleanly.
    if loc and not _GENERIC_LOC_RE.match(loc):
        segments = [s.strip() for s in re.split(r"[|;/]", loc) if s.strip()]
        for seg in segments:
            # If a single segment explicitly names a non-US country (e.g., "San Jose, Costa Rica"), reject that segment.
            if _has_non_us_signal(seg):
                continue
            if _has_us_signal(seg):
                return True
        if any(_has_non_us_signal(seg) for seg in segments):
            return False
        # Concrete but unrecognized location (e.g., "Peru - Lima", "Zurich"): require explicit US in title, else False.
        return _has_us_signal(ttl)

    # 2. Generic/blank location ("Remote", "In-Office", "Hybrid", "2 Locations", ""): check title then description.
    if _has_us_signal(ttl) and not _has_non_us_signal(ttl):
        return True
    if _has_non_us_signal(ttl):
        return False

    desc_check = (description or "")[:2500]
    # Only use explicit US markers (_DESC_US_RE) on prose — never run 2-letter state-code regexes against JD text.
    if _DESC_US_RE.search(desc_check) and not _DESC_NON_US_RE.search(desc_check):
        return True
    return False


def tokenize(text: str) -> list[str]:
    words = re.findall(r"[a-zA-Z][a-zA-Z0-9+#/-]{1,}", (text or "").lower())
    return [w for w in words if w not in STOPWORDS and len(w) > 2]
