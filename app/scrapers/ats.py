from __future__ import annotations

import asyncio
import html
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36 JobRadar/1.0"
)

ATS_URL_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("greenhouse", re.compile(r"(?:job-)?boards(?:-api)?\.greenhouse\.io/(?:v1/boards/)?(?:embed/job_board\?for=)?([a-zA-Z0-9_-]+)", re.I)),
    ("greenhouse", re.compile(r"boards\.greenhouse\.io/([a-zA-Z0-9_-]+)", re.I)),
    ("lever", re.compile(r"(?:api|jobs)\.(?:eu\.)?lever\.co/(?:v0/postings/)?([a-zA-Z0-9_-]+)", re.I)),
    ("ashby", re.compile(r"(?:api|jobs)\.ashbyhq\.com/(?:posting-api/job-board/)?([a-zA-Z0-9_.-]+)", re.I)),
    ("smartrecruiters", re.compile(r"(?:jobs|careers|api)\.smartrecruiters\.com/(?:v1/companies/)?([a-zA-Z0-9_.-]+)", re.I)),
]


def strip_html(raw: str | None) -> str:
    if not raw:
        return ""
    text = html.unescape(raw)
    soup = BeautifulSoup(text, "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    lines = [line.strip() for line in soup.get_text("\n").splitlines()]
    return "\n".join(line for line in lines if line)


def detect_remote_type(title: str, location: str, description: str = "", is_remote_flag: bool | None = None) -> str:
    if is_remote_flag is True:
        return "remote"
    combined = f"{title} {location}".lower()
    if any(k in combined for k in ("hybrid",)):
        return "hybrid"
    if any(k in combined for k in ("remote", "distributed", "anywhere", "work from home")):
        return "remote"
    if location.strip():
        # Check description snippet only briefly
        desc_head = description[:500].lower()
        if "hybrid" in desc_head:
            return "hybrid"
        if "fully remote" in desc_head or "remote-first" in desc_head:
            return "remote"
        return "onsite"
    return "unknown"


def _epoch_ms_to_iso(value: Any) -> str | None:
    if not value:
        return None
    try:
        ms = float(value)
        if ms > 1e12:
            ms /= 1000.0
        return datetime.fromtimestamp(ms, tz=timezone.utc).replace(microsecond=0).isoformat()
    except (ValueError, TypeError, OSError):
        return None


def detect_ats_from_url(url: str) -> tuple[str, str] | None:
    """Return (ats_type, slug_or_url) if URL directly points to Greenhouse, Lever, Ashby, or Workday."""
    cleaned = url.strip()
    if not cleaned:
        return None
    # Workday URL: https://{tenant}.wd{N}.myworkdayjobs.com/{optional locale}/{site}...
    if re.search(r"myworkdayjobs\.com", cleaned, re.I):
        return ("workday", cleaned)
    # Special case: embed/job_board?for=slug
    m_embed = re.search(r"greenhouse\.io/.*[?&]for=([a-zA-Z0-9_-]+)", cleaned, re.I)
    if m_embed:
        return ("greenhouse", m_embed.group(1).lower())
    for ats_type, pattern in ATS_URL_PATTERNS:
        m = pattern.search(cleaned)
        if m:
            slug = m.group(1).strip("/")
            if slug.lower() in {"v0", "v1", "embed", "posting-api", "postings", "boards", "job-board"}:
                continue
            return (ats_type, slug)
    return None


def _parse_workday_posted_on(text: str | None) -> str | None:
    """Convert Workday relative date strings ('Posted Today', 'Posted 3 Days Ago') to UTC ISO."""
    if not text:
        return None
    low = text.strip().lower()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    if "today" in low or "hour" in low or "minute" in low or "just posted" in low:
        return now.isoformat()
    if "yesterday" in low:
        return (now - timedelta(days=1)).isoformat()
    m = re.search(r"(\d+)\+?\s*days?\s+ago", low)
    if m:
        days = int(m.group(1))
        return (now - timedelta(days=days)).isoformat()
    return None


def _parse_workday_endpoints(board_url: str) -> tuple[str, str, str]:
    """Return (host, tenant, site) from a Workday jobs URL."""
    parsed = urlparse(board_url.strip())
    host = parsed.netloc
    tenant = host.split(".")[0]
    parts = [p for p in parsed.path.split("/") if p]
    # Remove locale prefixes like 'en-US' or 'en', and trailing 'jobs' if user pasted an API URL
    locale_re = re.compile(r"^[a-z]{2}(?:-[a-zA-Z]{2})?$")
    if parts and parts[0].lower() == "wday" and len(parts) >= 4:
        return host, parts[2], parts[3]
    filtered = [p for p in parts if not locale_re.match(p) and p.lower() != "job"]
    # If URL contains /job/..., take the segment before 'job'
    if "job" in [p.lower() for p in parts]:
        idx = [p.lower() for p in parts].index("job")
        before = [p for p in parts[:idx] if not locale_re.match(p)]
        site = before[-1] if before else tenant
    else:
        site = filtered[0] if filtered else tenant
    return host, tenant, site


async def fetch_workday(
    client: httpx.AsyncClient,
    board_url: str,
    max_pages: int = 3,
    fetch_details_limit: int = 40,
) -> list[dict[str, Any]]:
    """Fetch newest jobs from a public Workday CXS JSON endpoint."""
    from app.services.skills import _SENIOR_MID_TITLE_RE

    host, tenant, site = _parse_workday_endpoints(board_url)
    api_url = f"https://{host}/wday/cxs/{tenant}/{site}/jobs"
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
        "Content-Type": "application/json",
    }

    raw_posts: list[dict[str, Any]] = []
    for page in range(max_pages):
        offset = page * 20
        resp = await client.post(
            api_url,
            json={"appliedFacets": {}, "limit": 20, "offset": offset, "searchText": ""},
            headers=headers,
        )
        if resp.status_code == 429:
            if page == 0:
                resp.raise_for_status()
            break
        resp.raise_for_status()
        data = resp.json()
        posts = data.get("jobPostings") or []
        if not posts:
            break
        raw_posts.extend(posts)
        if len(posts) < 20:
            break

    # Fetch full descriptions and real office locations for plausible entry-level postings
    detail_sem = asyncio.Semaphore(3)
    descriptions: dict[str, str] = {}
    locations_by_path: dict[str, str] = {}

    async def load_detail(ext_path: str) -> None:
        async with detail_sem:
            try:
                d_url = f"https://{host}/wday/cxs/{tenant}/{site}{ext_path}"
                dr = await client.get(d_url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
                if dr.status_code == 200:
                    info = dr.json().get("jobPostingInfo") or {}
                    desc_html = info.get("jobDescription") or ""
                    descriptions[ext_path] = strip_html(desc_html)
                    primary_loc = str(info.get("location") or "").strip()
                    addl_locs = info.get("additionalLocations") or []
                    all_locs: list[str] = []
                    for loc_item in [primary_loc, *(str(x).strip() for x in addl_locs if x)]:
                        if loc_item and loc_item not in all_locs:
                            all_locs.append(loc_item)
                    if all_locs:
                        locations_by_path[ext_path] = " | ".join(all_locs)
            except Exception:
                pass

    paths_to_fetch = [
        p["externalPath"]
        for p in raw_posts
        if p.get("externalPath") and not _SENIOR_MID_TITLE_RE.search(p.get("title") or "")
    ][:fetch_details_limit]
    if paths_to_fetch:
        await asyncio.gather(*(load_detail(ep) for ep in paths_to_fetch))

    results: list[dict[str, Any]] = []
    for p in raw_posts:
        title = (p.get("title") or "").strip()
        if not title:
            continue
        ext_path = p.get("externalPath") or ""
        loc = (locations_by_path.get(ext_path) or p.get("locationsText") or "").strip()
        job_url = f"https://{host}/{site}{ext_path}" if ext_path else board_url
        desc = descriptions.get(ext_path, "")
        bullet_fields = p.get("bulletFields") or []
        ext_id = str(bullet_fields[0]) if bullet_fields else ext_path
        results.append(
            {
                "external_id": ext_id,
                "title": title,
                "location": loc,
                "remote_type": detect_remote_type(title, loc, desc),
                "department": "",
                "url": job_url,
                "description_text": desc,
                "posted_at": _parse_workday_posted_on(p.get("postedOn")),
            }
        )
    return results


async def fetch_smartrecruiters(
    client: httpx.AsyncClient,
    slug: str,
    fetch_details_limit: int = 35,
) -> list[dict[str, Any]]:
    """Fetch newest jobs from SmartRecruiters public JSON API."""
    from app.services.skills import _SENIOR_MID_TITLE_RE

    url = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=100"
    resp = await client.get(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    resp.raise_for_status()
    raw_jobs = resp.json().get("content") or []

    # Fetch full descriptions for plausible entry-level US postings
    detail_sem = asyncio.Semaphore(4)
    descriptions: dict[str, str] = {}

    async def load_sr_detail(jid: str) -> None:
        async with detail_sem:
            try:
                dr = await client.get(
                    f"https://api.smartrecruiters.com/v1/companies/{slug}/postings/{jid}",
                    headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
                )
                if dr.status_code == 200:
                    ad = dr.json().get("jobAd", {}).get("sections", {})
                    parts = [
                        strip_html((ad.get(k) or {}).get("text") or "")
                        for k in ("companyDescription", "jobDescription", "qualifications", "additionalInformation")
                    ]
                    descriptions[jid] = "\n\n".join(p for p in parts if p)
            except Exception:
                pass

    ids_to_fetch = [
        str(j["id"])
        for j in raw_jobs
        if j.get("id") and not _SENIOR_MID_TITLE_RE.search(j.get("name") or "")
    ][:fetch_details_limit]
    if ids_to_fetch:
        await asyncio.gather(*(load_sr_detail(jid) for jid in ids_to_fetch))

    results: list[dict[str, Any]] = []
    for j in raw_jobs:
        title = (j.get("name") or "").strip()
        if not title:
            continue
        jid = str(j.get("id") or "")
        loc_obj = j.get("location") or {}
        loc_parts = [loc_obj.get("city") or "", loc_obj.get("region") or "", (loc_obj.get("country") or "").upper()]
        loc = ", ".join(p for p in loc_parts if p)
        is_remote = bool(loc_obj.get("remote"))
        dept = (j.get("department") or {}).get("label") or ""
        desc = descriptions.get(jid, "")
        job_url = f"https://jobs.smartrecruiters.com/{slug}/{jid}"
        results.append(
            {
                "external_id": jid,
                "title": title,
                "location": loc,
                "remote_type": detect_remote_type(title, loc, desc, is_remote),
                "department": dept,
                "url": job_url,
                "description_text": desc,
                "posted_at": j.get("releasedDate") or None,
            }
        )
    return results


async def fetch_greenhouse(client: httpx.AsyncClient, slug: str) -> list[dict[str, Any]]:
    url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
    resp = await client.get(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    resp.raise_for_status()
    data = resp.json()
    raw_jobs = data.get("jobs", []) or []
    results: list[dict[str, Any]] = []
    for job in raw_jobs:
        title = (job.get("title") or "").strip()
        if not title:
            continue
        loc = (job.get("location") or {}).get("name") or ""
        depts = [d.get("name", "") for d in (job.get("departments") or []) if d.get("name")]
        desc = strip_html(job.get("content"))
        results.append(
            {
                "external_id": str(job.get("id", "")),
                "title": title,
                "location": loc.strip(),
                "remote_type": detect_remote_type(title, loc, desc),
                "department": ", ".join(depts),
                "url": job.get("absolute_url") or f"https://boards.greenhouse.io/{slug}/jobs/{job.get('id', '')}",
                "description_text": desc,
                "posted_at": job.get("first_published") or job.get("updated_at") or None,
            }
        )
    return results


async def fetch_lever(client: httpx.AsyncClient, slug: str) -> list[dict[str, Any]]:
    url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
    resp = await client.get(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    resp.raise_for_status()
    raw_jobs = resp.json()
    if not isinstance(raw_jobs, list):
        return []
    results: list[dict[str, Any]] = []
    for job in raw_jobs:
        title = (job.get("text") or "").strip()
        if not title:
            continue
        cats = job.get("categories") or {}
        loc = (cats.get("location") or "").strip()
        if not loc and isinstance(cats.get("allLocations"), list):
            loc = ", ".join(cats.get("allLocations")[:3])
        dept = (cats.get("team") or cats.get("department") or "").strip()
        parts: list[str] = []
        if job.get("descriptionPlain"):
            parts.append(str(job["descriptionPlain"]).strip())
        elif job.get("description"):
            parts.append(strip_html(job["description"]))
        for lst in job.get("lists") or []:
            hdr = (lst.get("text") or "").strip()
            body = strip_html(lst.get("content") or "")
            if hdr:
                parts.append(f"\n{hdr}\n{body}")
            elif body:
                parts.append(body)
        if job.get("additionalPlain"):
            parts.append(str(job["additionalPlain"]).strip())
        desc = "\n".join(parts).strip()
        workplace = (job.get("workplaceType") or "").lower()
        remote_type = (
            "remote"
            if workplace == "remote"
            else "hybrid"
            if workplace == "hybrid"
            else "onsite"
            if workplace in ("onsite", "on-site")
            else detect_remote_type(title, loc, desc)
        )
        results.append(
            {
                "external_id": str(job.get("id", "")),
                "title": title,
                "location": loc,
                "remote_type": remote_type,
                "department": dept,
                "url": job.get("hostedUrl") or job.get("applyUrl") or f"https://jobs.lever.co/{slug}/{job.get('id', '')}",
                "description_text": desc,
                "posted_at": _epoch_ms_to_iso(job.get("createdAt")),
            }
        )
    return results


async def fetch_ashby(client: httpx.AsyncClient, slug: str) -> list[dict[str, Any]]:
    url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
    resp = await client.get(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    resp.raise_for_status()
    data = resp.json()
    raw_jobs = data.get("jobs", []) or []
    results: list[dict[str, Any]] = []
    for job in raw_jobs:
        if job.get("isListed") is False:
            continue
        title = (job.get("title") or "").strip()
        if not title:
            continue
        loc = (job.get("location") or "").strip()
        secondary = job.get("secondaryLocations") or []
        if secondary and isinstance(secondary, list):
            extra = [s.get("location", "") for s in secondary if isinstance(s, dict) and s.get("location")]
            if extra:
                loc = ", ".join([loc, *extra[:2]]) if loc else ", ".join(extra[:3])
        desc = (job.get("descriptionPlain") or "").strip() or strip_html(job.get("descriptionHtml"))
        dept = (job.get("department") or job.get("team") or "").strip()
        results.append(
            {
                "external_id": str(job.get("id", "")),
                "title": title,
                "location": loc,
                "remote_type": detect_remote_type(title, loc, desc, job.get("isRemote")),
                "department": dept,
                "url": job.get("jobUrl") or job.get("applyUrl") or f"https://jobs.ashbyhq.com/{slug}/{job.get('id', '')}",
                "description_text": desc,
                "posted_at": job.get("publishedAt") or None,
            }
        )
    return results


def _extract_json_ld_jobs(soup: BeautifulSoup, base_url: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for script in soup.find_all("script", attrs={"type": re.compile(r"application/ld\+json", re.I)}):
        raw = script.string or script.get_text()
        if not raw:
            continue
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            continue
        candidates = payload if isinstance(payload, list) else [payload]
        if isinstance(payload, dict) and isinstance(payload.get("@graph"), list):
            candidates.extend(payload["@graph"])
        for item in candidates:
            if not isinstance(item, dict):
                continue
            item_type = item.get("@type")
            types = [item_type] if isinstance(item_type, str) else (item_type or [])
            if not any(str(t).lower() == "jobposting" for t in types):
                continue
            title = (item.get("title") or "").strip()
            if not title:
                continue
            loc = ""
            job_loc = item.get("jobLocation")
            if isinstance(job_loc, list) and job_loc:
                job_loc = job_loc[0]
            if isinstance(job_loc, dict):
                addr = job_loc.get("address") or {}
                if isinstance(addr, dict):
                    parts = [addr.get("addressLocality", ""), addr.get("addressRegion", ""), addr.get("addressCountry", "")]
                    loc = ", ".join(p for p in parts if p)
            is_remote = str(item.get("jobLocationType", "")).upper() == "TELECOMMUTE"
            desc = strip_html(item.get("description") or "")
            job_url = item.get("url") or base_url
            found.append(
                {
                    "external_id": str(item.get("identifier", {}).get("value", "")) if isinstance(item.get("identifier"), dict) else str(item.get("identifier") or ""),
                    "title": title,
                    "location": loc,
                    "remote_type": detect_remote_type(title, loc, desc, is_remote),
                    "department": str(item.get("occupationalCategory") or ""),
                    "url": urljoin(base_url, job_url),
                    "description_text": desc,
                    "posted_at": item.get("datePosted") or None,
                }
            )
    return found


def _extract_embedded_ats(html_text: str) -> tuple[str, str] | None:
    """Inspect career page HTML for embedded/linked Greenhouse, Lever, or Ashby boards."""
    for ats_type, pattern in ATS_URL_PATTERNS:
        for m in pattern.finditer(html_text):
            slug = m.group(1).strip("/")
            if slug.lower() in {"v0", "v1", "embed", "posting-api", "postings", "boards", "job-board", "api", "static", "assets"}:
                continue
            return (ats_type, slug)
    m_embed = re.search(r"greenhouse\.io/.*[?&]for=([a-zA-Z0-9_-]+)", html_text, re.I)
    if m_embed:
        return ("greenhouse", m_embed.group(1).lower())
    return None


def _extract_job_links(soup: BeautifulSoup, base_url: str) -> list[dict[str, Any]]:
    """Fallback heuristic extractor for static HTML career pages."""
    base_host = urlparse(base_url).netloc
    job_path_re = re.compile(r"/(jobs?|careers?|positions?|openings?|roles?|opportunities?)/[^/#?]+", re.I)
    skip_titles = {"apply", "apply now", "view all", "learn more", "read more", "see all", "back", "careers", "jobs", "open roles", "home"}
    seen_urls: set[str] = set()
    results: list[dict[str, Any]] = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        full_url = urljoin(base_url, href)
        parsed = urlparse(full_url)
        if parsed.scheme not in ("http", "https"):
            continue
        if parsed.netloc != base_host and not any(d in parsed.netloc for d in ("greenhouse.io", "lever.co", "ashbyhq.com", "workdayjobs.com", "smartrecruiters.com")):
            continue
        if not job_path_re.search(parsed.path):
            continue
        title = " ".join(a.get_text(" ").split()).strip()
        if not title or len(title) < 5 or len(title) > 140:
            continue
        if title.lower() in skip_titles:
            continue
        if full_url in seen_urls:
            continue
        seen_urls.add(full_url)
        results.append(
            {
                "external_id": "",
                "title": title,
                "location": "",
                "remote_type": detect_remote_type(title, ""),
                "department": "",
                "url": full_url,
                "description_text": "",
                "posted_at": None,
            }
        )
    return results


async def fetch_generic_career_page(client: httpx.AsyncClient, url: str) -> tuple[list[dict[str, Any]], tuple[str, str] | None]:
    """Fetch a generic career page.

    Returns (jobs, detected_ats). If an embedded Greenhouse/Lever/Ashby board is found,
    queries that ATS API directly and returns detected_ats so the caller can upgrade the company record.
    """
    resp = await client.get(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"})
    resp.raise_for_status()
    html_text = resp.text

    detected = _extract_embedded_ats(html_text) or detect_ats_from_url(str(resp.url))
    if detected:
        ats_type, slug = detected
        try:
            if ats_type == "greenhouse":
                jobs = await fetch_greenhouse(client, slug)
            elif ats_type == "lever":
                jobs = await fetch_lever(client, slug)
            elif ats_type == "ashby":
                jobs = await fetch_ashby(client, slug)
            else:
                jobs = []
            if jobs:
                return jobs, detected
        except Exception:
            # Fall through to JSON-LD / HTML link extraction
            pass

    soup = BeautifulSoup(html_text, "html.parser")
    ld_jobs = _extract_json_ld_jobs(soup, str(resp.url))
    if ld_jobs:
        return ld_jobs, None

    return _extract_job_links(soup, str(resp.url)), None


SIMPLIFY_NEWGRAD_URL = "https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/dev/.github/scripts/listings.json"


async def fetch_simplify_newgrad(client: httpx.AsyncClient, max_age_days: int = 30) -> list[dict[str, Any]]:
    """Fetch official SimplifyJobs New-Grad-Positions JSON feed (100% entry-level new grad roles)."""
    resp = await client.get(SIMPLIFY_NEWGRAD_URL, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    resp.raise_for_status()
    listings = resp.json()
    if not isinstance(listings, list):
        return []

    cutoff_ts = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).timestamp()
    results: list[dict[str, Any]] = []
    for item in listings:
        if not item.get("active") or not item.get("is_visible"):
            continue
        title = (item.get("title") or "").strip()
        url = (item.get("url") or "").strip()
        if not title or not url:
            continue
        date_posted = item.get("date_posted") or item.get("date_updated")
        try:
            ts = float(date_posted) if date_posted else 0.0
            if ts > 1e12:
                ts /= 1000.0
            if ts and ts < cutoff_ts:
                continue
            posted_iso = datetime.fromtimestamp(ts, tz=timezone.utc).replace(microsecond=0).isoformat() if ts else None
        except (ValueError, TypeError, OSError):
            posted_iso = None

        locs = item.get("locations") or []
        loc = " | ".join(str(x).strip() for x in locs if x) if isinstance(locs, list) else str(locs)
        company = (item.get("company_name") or "Unknown").strip()
        cat = str(item.get("category") or "").strip()
        sponsorship = str(item.get("sponsorship") or "").strip()
        desc = f"New Grad / Entry-Level position at {company}. Category: {cat}. Locations: {loc}. Sponsorship: {sponsorship}. Source: Simplify New-Grad Positions."
        results.append(
            {
                "external_id": str(item.get("id") or ""),
                "company_name": company,
                "title": title,
                "location": loc,
                "remote_type": detect_remote_type(title, loc, desc),
                "department": cat,
                "url": url,
                "description_text": desc,
                "posted_at": posted_iso,
                "force_experience_level": "new_grad",
            }
        )
    return results


def _parse_yc_created_at(text: str | None) -> str | None:
    if not text:
        return None
    low = text.strip().lower()
    now = datetime.now(timezone.utc).replace(microsecond=0)
    if "hour" in low or "minute" in low or "today" in low or "just" in low:
        return now.isoformat()
    m = re.search(r"(\d+)\s*day", low)
    if m:
        return (now - timedelta(days=int(m.group(1)))).isoformat()
    m_mo = re.search(r"(\d+)\s*month", low)
    if m_mo:
        return (now - timedelta(days=int(m_mo.group(1)) * 30)).isoformat()
    return None


async def fetch_yc_jobs(client: httpx.AsyncClient) -> list[dict[str, Any]]:
    """Fetch public Y Combinator startup job postings from ycombinator.com/jobs role pages."""
    pages = [
        "https://www.ycombinator.com/jobs",
        "https://www.ycombinator.com/jobs/role/product-manager",
        "https://www.ycombinator.com/jobs/role/software-engineer",
        "https://www.ycombinator.com/jobs/role/designer",
        "https://www.ycombinator.com/jobs/role/operations",
        "https://www.ycombinator.com/jobs/role/science",
    ]
    seen_ids: set[str] = set()
    results: list[dict[str, Any]] = []

    for page_url in pages:
        try:
            resp = await client.get(page_url, headers={"User-Agent": USER_AGENT, "Accept": "text/html"})
            if resp.status_code != 200:
                continue
            soup = BeautifulSoup(resp.text, "html.parser")
            div = soup.find(attrs={"data-page": True})
            if not div:
                continue
            props = json.loads(div["data-page"]).get("props", {})
            postings = props.get("jobPostings") or []
            for p in postings:
                jid = str(p.get("id") or "")
                if jid and jid in seen_ids:
                    continue
                if jid:
                    seen_ids.add(jid)
                title = (p.get("title") or "").strip()
                if not title:
                    continue
                company = (p.get("companyName") or "YC Startup").strip()
                loc = (p.get("location") or "").strip()
                rel_url = (p.get("url") or "").strip()
                job_url = urljoin("https://www.ycombinator.com", rel_url) if rel_url else page_url
                min_exp = str(p.get("minExperience") or "").strip()
                job_type = str(p.get("type") or "").strip()
                role_tag = str(p.get("role") or "").strip()
                desc = f"Y Combinator startup role at {company}. Role: {role_tag}. Type: {job_type}. Minimum experience: {min_exp or 'Not specified'}. Location: {loc}."
                if min_exp and re.search(r"\b(?:0|any|none)\b", min_exp, re.I):
                    desc += " 0-1 years experience (entry-level / new grad friendly)."
                elif min_exp:
                    desc += f" Requires {min_exp} of experience."
                results.append(
                    {
                        "external_id": jid,
                        "company_name": company,
                        "title": title,
                        "location": loc,
                        "remote_type": detect_remote_type(title, loc, desc),
                        "department": role_tag,
                        "url": job_url,
                        "description_text": desc,
                        "posted_at": _parse_yc_created_at(p.get("createdAt")),
                    }
                )
        except Exception:
            continue
    return results
