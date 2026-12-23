from __future__ import annotations

import re
from typing import Any

# Curated catalog of entry-level tech roles outside typical PM / Project Manager / Analyst searches.
# Each rule checks case-insensitive regex signals across resume raw text + parsed skills.
ADJACENT_ROLE_CATALOG: list[dict[str, Any]] = [
    {
        "role_title": "UX Researcher (Quantitative / Mixed-Methods)",
        "search_keywords": ["ux researcher", "user researcher", "quantitative researcher", "research analyst"],
        "example_companies": ["Google", "Meta", "Airbnb", "Figma", "Notion", "Duolingo"],
        "signals": [
            ("HCI / Human-Computer Interaction", r"\bhci\b|human[\s-]computer\s+interaction"),
            ("usability testing", r"usability\s+test|task\s+completion|usability\s+friction"),
            ("surveys & interviews", r"\bsurveys?\b|\binterviews?\b|user\s+feedback"),
            ("user interaction logs", r"user\s+interaction|behavioral\s+trends|usage\s+patterns"),
            ("Figma / prototyping", r"\bfigma\b|wirefram|prototyp"),
            ("SQL / Python data analysis", r"\bsql\b|\bpython\b|data[\s-]visualiz"),
        ],
        "summary_template": "Strong fit because your resume combines {signals} — classic mixed-methods UX research credentials that most CS grads lack.",
    },
    {
        "role_title": "UX Engineer / Design Technologist",
        "search_keywords": ["ux engineer", "design technologist", "prototyping engineer", "product engineer"],
        "example_companies": ["Google", "Apple", "Figma", "Vercel", "Linear", "Airbnb"],
        "signals": [
            ("CS + HCI background", r"computer\s+science|human[\s-]computer\s+interaction|\bhci\b"),
            ("Figma", r"\bfigma\b"),
            ("Flutter / frontend / UI", r"\bflutter\b|\bdart\b|\breact\b|html|css|javascript|typescript|interface"),
            ("usability testing", r"usability|user\s+requirements|workflow"),
            ("API integration", r"rest\s+api|plugin\s+api|\bapis?\b"),
        ],
        "summary_template": "You bridge design and engineering ({signals}) — ideal for UX Engineer or Design Technologist roles where teams want prototypes built in real code.",
    },
    {
        "role_title": "Associate Solutions Engineer / Forward Deployed Engineer",
        "search_keywords": ["solutions engineer", "forward deployed engineer", "sales engineer", "customer engineer"],
        "example_companies": ["Palantir", "Databricks", "Stripe", "Cloudflare", "OpenAI", "Scale AI"],
        "signals": [
            ("Python / SQL / APIs", r"\bpython\b|\bsql\b|rest\s+api|\bflask\b|\bapis?\b"),
            ("client / customer communication", r"customer|client|in[\s-]person,\s*phone"),
            ("vendor / external coordination", r"external\s+fabrication|vendor|cross[\s-]functional"),
            ("requirements gathering", r"requirements|specifications|clarify\s+product"),
            ("CS degree", r"computer\s+science|\bb\.?a\.?\b|\bb\.?s\.?\b"),
        ],
        "summary_template": "You pair technical building skills with direct stakeholder/customer communication ({signals}) — a standout profile for client-facing engineering roles.",
    },
    {
        "role_title": "Technical Solutions Consultant / Implementation Consultant",
        "search_keywords": ["implementation consultant", "solutions consultant", "implementation specialist", "onboarding specialist"],
        "example_companies": ["Stripe", "Ramp", "Brex", "Plaid", "Salesforce", "Datadog"],
        "signals": [
            ("data cleaning & validation", r"clean,\s*and\s*validate|data\s+accuracy|discrepancies"),
            ("SQL / Python / Excel", r"\bsql\b|\bpython\b|\bexcel\b"),
            ("workflow & reporting automation", r"reporting\s+workflows|report\s+preparation|scheduling\s+tracker"),
            ("vendor / ops coordination", r"operations\s+team|external\s+fabrication|coordinate\s+appointments"),
            ("requirements translation", r"gather\s+preferences|requirements|clear\s+instructions"),
        ],
        "summary_template": "Your hands-on record turning messy real-world data into clean workflows ({signals}) maps directly to Implementation & Technical Solutions roles.",
    },
    {
        "role_title": "AI / ML Evaluation & Trust / Safety Analyst",
        "search_keywords": ["ai evaluation", "ml evaluation", "trust and safety analyst", "model evaluation", "human data"],
        "example_companies": ["OpenAI", "Anthropic", "Scale AI", "Google DeepMind", "Cohere", "Meta"],
        "signals": [
            ("Machine Learning / AI coursework or research", r"machine\s+learning|introduction\s+to\s+ai|ai\s+research"),
            ("PyTorch / ML frameworks", r"\bpytorch\b|avalanche|continual\s+learning|benchmark"),
            ("behavioral / interaction analysis", r"user\s+interaction|50k\+|behavioral\s+trends|evaluat"),
            ("Python & SQL", r"\bpython\b|\bsql\b"),
            ("cross-functional research communication", r"research\s+assistant|findings\s+and\s+recommendations"),
        ],
        "summary_template": "Entry-level AI safety & evaluation teams love candidates who combine {signals} — a fast-growing lane alongside traditional PM/Analyst roles.",
    },
    {
        "role_title": "Technical Product Designer / Interaction Designer",
        "search_keywords": ["product designer", "interaction designer", "ui/ux designer", "associate product designer"],
        "example_companies": ["Figma", "Notion", "Duolingo", "Airbnb", "Spotify", "Uber"],
        "signals": [
            ("HCI track", r"\bhci\b|human[\s-]computer\s+interaction"),
            ("Figma", r"\bfigma\b"),
            ("usability evaluation & metrics", r"usability|unassisted\s+task\s+completion|44[\s-]second|friction"),
            ("user surveys & interviews", r"surveys?\s+and\s+\d+\s+interviews|user\s+requirements"),
            ("portfolio / GitHub", r"portfolio"),
        ],
        "summary_template": "With {signals}, you qualify for Associate Product Designer / Interaction Designer roles at companies that prize technical designers.",
    },
    {
        "role_title": "Analytics Engineer / Data Operations Analyst",
        "search_keywords": ["analytics engineer", "data operations analyst", "data ops", "data quality analyst"],
        "example_companies": ["Stripe", "Databricks", "Coinbase", "Plaid", "Snowflake", "dbt Labs"],
        "signals": [
            ("SQL & Database Systems", r"\bsql\b|database\s+systems"),
            ("Python data wrangling", r"\bpython\b|clean,\s*and\s*validate"),
            ("Excel business modeling", r"business\s+modeling\s+with\s+excel|\bexcel\b"),
            ("data validation & accuracy", r"data\s+accuracy|discrepancies|structured\s+records|1,000\+"),
            ("reporting workflow impact", r"50%\s+reduction|report\s+preparation"),
        ],
        "summary_template": "Your data hygiene and SQL/Python foundation ({signals}) is a direct match for Data Ops and Associate Analytics Engineer positions.",
    },
    {
        "role_title": "Developer Advocate / Developer Experience (DevEx) Associate",
        "search_keywords": ["developer advocate", "developer experience", "devex", "technical writer"],
        "example_companies": ["Vercel", "Cloudflare", "Stripe", "GitHub", "Twilio", "Postman"],
        "signals": [
            ("plugin / REST APIs", r"plugin\s+api|rest\s+api|\bflask\b"),
            ("open-source contributions", r"open[\s-]source|github"),
            ("documentation & benchmarking", r"benchmark|document|recommendations"),
            ("cross-functional communication", r"cross[\s-]functional|10[\s-]member"),
        ],
        "summary_template": "You've already built with APIs, contributed to open source, and communicated technical work ({signals}) — strong foundations for DevEx & Technical Writing.",
    },
]


def suggest_adjacent_roles(
    raw_text: str,
    parsed: dict[str, Any],
    current_keywords: list[str],
    max_results: int = 8,
) -> list[dict[str, Any]]:
    """Suggest adjacent entry-level roles outside the user's current radar keywords based on resume evidence."""
    text = f"{raw_text}\n{' '.join(parsed.get('skills', []))}"
    current_kw_lower = {k.strip().lower() for k in current_keywords if k.strip()}

    results: list[dict[str, Any]] = []
    for item in ADJACENT_ROLE_CATALOG:
        matched_labels: list[str] = []
        for label, pattern in item["signals"]:
            if re.search(pattern, text, re.I):
                matched_labels.append(label)
        if not matched_labels:
            continue

        total_signals = len(item["signals"])
        fit_score = min(98, round(40 + 58 * (len(matched_labels) / total_signals)))

        # Check which search keywords are not already on the user's radar
        missing_kws = [kw for kw in item["search_keywords"] if kw.lower() not in current_kw_lower]
        if not missing_kws:
            continue  # Fully covered by radar already

        sig_str = ", ".join(matched_labels[:4])
        results.append(
            {
                "role_title": item["role_title"],
                "fit_score": fit_score,
                "matched_signals": matched_labels,
                "why_you_qualify": item["summary_template"].format(signals=sig_str),
                "search_keywords": item["search_keywords"],
                "missing_keywords": missing_kws,
                "example_companies": item["example_companies"],
            }
        )

    results.sort(key=lambda r: r["fit_score"], reverse=True)
    return results[:max_results]
