from __future__ import annotations

import json
import re
from typing import Any

import httpx
from bs4 import BeautifulSoup

from app.db import db_session
from app.scrapers.ats import USER_AGENT, detect_ats_from_url

VC_BOARDS: list[dict[str, str]] = [
    {"name": "Accel", "url": "https://jobs.accel.com/jobs"},
    {"name": "General Catalyst", "url": "https://jobs.generalcatalyst.com/jobs"},
    {"name": "Khosla Ventures", "url": "https://jobs.khoslaventures.com/jobs"},
    {"name": "Greylock", "url": "https://jobs.greylock.com/jobs"},
    {"name": "a16z", "url": "https://jobs.a16z.com/jobs"},
    {"name": "Initialized Capital", "url": "https://jobs.initialized.com/jobs"},
    {"name": "Craft Ventures", "url": "https://jobs.craftventures.com/jobs"},
    {"name": "Sapphire Ventures", "url": "https://jobs.sapphireventures.com/jobs"},
    {"name": "GGV / Granite Asia", "url": "https://jobs.ggvc.com/jobs"},
    {"name": "Scale Venture Partners", "url": "https://jobs.scalevp.com/jobs"},
    {"name": "Thrive Capital", "url": "https://jobs.thrivecap.com/jobs"},
    {"name": "Menlo Ventures", "url": "https://jobs.menlovc.com/jobs"},
    {"name": "Foundation Capital", "url": "https://jobs.foundationcapital.com/jobs"},
    {"name": "True Ventures", "url": "https://jobs.trueventures.com/jobs"},
    {"name": "Lux Capital", "url": "https://jobs.luxcapital.com/jobs"},
    {"name": "NFX", "url": "https://jobs.nfx.com/jobs"},
    {"name": "Battery Ventures", "url": "https://jobs.battery.com/jobs"},
    {"name": "8VC", "url": "https://jobs.8vc.com/jobs"},
    {"name": "Insight Partners", "url": "https://jobs.insightpartners.com/jobs"},
    {"name": "FirstMark", "url": "https://jobs.firstmark.com/jobs"},
    {"name": "Lerer Hippeau", "url": "https://jobs.lererhippeau.com/jobs"},
    {"name": "Upfront Ventures", "url": "https://jobs.upfront.com/jobs"},
    {"name": "Greycroft", "url": "https://jobs.greycroft.com/jobs"},
    {"name": "Eniac Ventures", "url": "https://jobs.eniac.vc/jobs"},
    {"name": "Venrock", "url": "https://jobs.venrock.com/jobs"},
    {"name": "Point Nine", "url": "https://jobs.pointnine.com/jobs"},
    {"name": "BTV (Better Tomorrow)", "url": "https://jobs.btv.vc/jobs"},
    {"name": "NextView", "url": "https://jobs.nextview.vc/jobs"},
    {"name": "DCVC", "url": "https://jobs.dcvc.com/jobs"},
    {"name": "Primary VC", "url": "https://jobs.primary.vc/jobs"},
    {"name": "Madrona", "url": "https://jobs.madrona.com/jobs"},
    {"name": "Summit Partners", "url": "https://jobs.summitpartners.com/jobs"},
    {"name": "B Capital", "url": "https://jobs.b.capital/jobs"},
    {"name": "Techstars", "url": "https://jobs.techstars.com/jobs"},
]


def normalize_funding_stage(raw: str | None) -> str:
    s = (raw or "").strip().lower().replace("-", "_").replace(" ", "_")
    if not s:
        return "Startup"
    if "pre_seed" in s or "seed" in s or "angel" in s:
        return "Seed"
    if "series_a" in s:
        return "Series A"
    if "series_b" in s:
        return "Series B"
    if "series_c" in s:
        return "Series C"
    if any(k in s for k in ("series_d", "series_e", "series_f", "series_g", "late")):
        return "Series D+"
    if any(k in s for k in ("growth", "ipo", "public", "acquisition", "acquired", "private_equity")):
        return "Growth / Public"
    return "Startup"


def _map_topics_to_industry(topics: list[str] | None) -> str:
    joined = " ".join(str(t).lower() for t in (topics or []))
    if any(k in joined for k in ("health", "bio", "med", "clinical", "life science", "pharma")):
        return "Healthcare"
    if any(k in joined for k in ("energy", "climate", "oil", "clean", "sustainability")):
        return "Oil & Energy"
    if any(k in joined for k in ("fin", "bank", "pay", "insur", "crypto", "wealth")):
        return "Finance"
    if any(k in joined for k in ("aero", "defense", "robot", "hardware", "manufactur", "logistics", "supply")):
        return "Aerospace & Industrial"
    if any(k in joined for k in ("media", "gaming", "game", "entertain")):
        return "Media & Gaming"
    if any(k in joined for k in ("consumer", "retail", "commerce", "food", "travel")):
        return "Consumer"
    return "Tech"


def extract_startups_from_html(html_text: str, vc_name: str = "") -> list[dict[str, Any]]:
    """Extract portfolio startups + ATS slugs + funding stages from a Getro or standard VC job board HTML."""
    discovered: dict[str, dict[str, Any]] = {}
    soup = BeautifulSoup(html_text, "html.parser")

    # 1. Getro __NEXT_DATA__ structured extraction (includes exact funding stage & topics!)
    nd = soup.find("script", id="__NEXT_DATA__")
    if nd and nd.string:
        try:
            data = json.loads(nd.string)
            ist = data.get("props", {}).get("pageProps", {}).get("initialState") or {}
            jobs_list = ist.get("jobs", {}).get("found", []) if isinstance(ist.get("jobs"), dict) else []
            for j in jobs_list:
                if not isinstance(j, dict):
                    continue
                job_url = str(j.get("url") or "").strip()
                detected = detect_ats_from_url(job_url)
                if not detected:
                    continue
                ats_type, slug_or_url = detected
                if ats_type == "workday":
                    # Normalize to board root URL
                    slug_or_url = re.sub(r"/job/.*$", "", slug_or_url)
                org = j.get("organization") or {}
                comp_name = str(org.get("name") or slug_or_url).strip()
                stage = normalize_funding_stage(org.get("stage"))
                industry = _map_topics_to_industry(org.get("topics"))
                key = slug_or_url.lower()
                if key not in discovered:
                    discovered[key] = {
                        "name": comp_name,
                        "ats_type": ats_type,
                        "slug_or_url": slug_or_url,
                        "industry": industry,
                        "funding_stage": stage,
                        "vc_firm": vc_name,
                    }
        except Exception:
            pass

    # 2. Fallback HTML regex scan for Greenhouse, Ashby, and Lever board links (a16z, Greylock, etc.)
    patterns = [
        ("greenhouse", re.compile(r"https?://(?:job-)?boards\.greenhouse\.io/([a-zA-Z0-9_-]+)", re.I)),
        ("ashby", re.compile(r"https?://jobs\.ashbyhq\.com/([a-zA-Z0-9_.-]+)", re.I)),
        ("lever", re.compile(r"https?://jobs\.(?:eu\.)?lever\.co/([a-zA-Z0-9_-]+)", re.I)),
    ]
    skip_slugs = {"embed", "v0", "v1", "api", "static", "assets", "jobs", "postings"}
    for ats_type, pat in patterns:
        for m in pat.finditer(html_text):
            slug = m.group(1).strip("/")
            if not slug or slug.lower() in skip_slugs or len(slug) < 2:
                continue
            key = slug.lower()
            if key not in discovered:
                discovered[key] = {
                    "name": slug.replace("-", " ").replace("_", " ").title(),
                    "ats_type": ats_type,
                    "slug_or_url": slug,
                    "industry": "Tech",
                    "funding_stage": "Startup",
                    "vc_firm": vc_name,
                }

    return list(discovered.values())


async def import_vc_portfolio(
    vc_url: str,
    vc_name: str = "",
    stages: list[str] | None = None,
    max_companies: int = 25,
) -> dict[str, Any]:
    """Fetch a VC portfolio job board, extract startups with ATS links, and insert into companies."""
    name_label = vc_name.strip() or vc_url.replace("https://", "").split("/")[0]
    async with httpx.AsyncClient(timeout=20.0, follow_redirects=True, headers={"User-Agent": USER_AGENT}) as client:
        resp = await client.get(vc_url.strip())
        resp.raise_for_status()
        candidates = extract_startups_from_html(resp.text, vc_name=name_label)

    if stages:
        allowed = {s.strip().lower() for s in stages if s.strip()}
        candidates = [c for c in candidates if c["funding_stage"].lower() in allowed]

    candidates = candidates[: max(1, min(int(max_companies), 100))]

    added_ids: list[int] = []
    added_items: list[dict[str, Any]] = []
    skipped = 0

    with db_session() as conn:
        for c in candidates:
            existing = conn.execute(
                "SELECT id FROM companies WHERE LOWER(slug_or_url) = LOWER(?)", (c["slug_or_url"],)
            ).fetchone()
            if existing:
                skipped += 1
                continue
            cur = conn.execute(
                """
                INSERT INTO companies (name, ats_type, slug_or_url, industry, funding_stage, vc_firm, enabled)
                VALUES (?, ?, ?, ?, ?, ?, 1)
                """,
                (c["name"], c["ats_type"], c["slug_or_url"], c["industry"], c["funding_stage"], c["vc_firm"]),
            )
            cid = int(cur.lastrowid)
            added_ids.append(cid)
            added_items.append({**c, "id": cid})

    return {
        "vc_name": name_label,
        "vc_url": vc_url,
        "discovered": len(candidates),
        "added": len(added_ids),
        "skipped_existing": skipped,
        "added_ids": added_ids,
        "startups": added_items,
    }
