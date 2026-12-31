"""Modular job discovery adapters using only permitted public APIs and feeds.

Supported source types:
- greenhouse: Public Greenhouse Job Board API (boards-api.greenhouse.io)
- lever:      Public Lever Postings API (api.lever.co)
- ashby:      Public Ashby Job Board API (api.ashbyhq.com)
- rss:        Public RSS/Atom job feeds where terms allow
- sample:     Built-in offline sample listings for beginner testing
"""

from __future__ import annotations

import html
import ipaddress
import re
import socket
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

from app.config import settings


@dataclass
class RawJob:
    employer_name: str
    title: str
    original_url: str
    source_name: str
    source_type: str
    source_job_id: str = ""
    description: str = ""
    location: str = "India"
    work_arrangement: str = "Unspecified"
    experience_requirement: str = "Unspecified"
    employment_type: str = "Unspecified"
    salary: str | None = None
    eligibility_criteria: str | None = None
    application_deadline: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


TAG_RE = re.compile(r"<[^>]+>")


def strip_html(value: str | None, max_len: int = 1200) -> str:
    if not value:
        return ""
    text = html.unescape(TAG_RE.sub(" ", value))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:max_len]


def infer_category(title: str, description: str = "") -> str:
    text = f"{title} {description[:300]}".lower()
    if any(k in text for k in ("intern", "trainee", "graduate program", "apprentice", "campus")):
        return "Internships and graduate programmes"
    if any(
        k in text
        for k in (
            "product manager",
            "product management",
            "associate product",
            "product owner",
            "product analyst",
            "product specialist",
            "product ops",
            "product operations",
            "product strategy",
            "technical product",
            "group product",
            "apm ",
        )
    ) or re.search(r"\bapm\b|\bpm\b", title.lower()):
        return "Product management"
    if any(k in text for k in ("data", "analyst", "analytics", "ml", "machine learning", "ai ", "scientist")):
        return "Data analytics and AI/ML"
    if any(k in text for k in ("marketing", "seo", "social media", "growth", "brand", "campaign")):
        return "Marketing and digital marketing"
    if any(k in text for k in ("finance", "accounting", "accountant", "audit", "tax", "fp&a")):
        return "Finance and accounting"
    if any(k in text for k in ("sales", "business development", "sdr", "bdr", "account executive")):
        return "Business development and sales"
    if any(k in text for k in ("human resource", "hr ", "talent", "recruiter", "people ops")):
        return "Human resources"
    if any(k in text for k in ("design", "ux", "ui", "content writer", "copywriter", "graphic")):
        return "Design and content"
    if any(k in text for k in ("operations", "ops", "project manager", "program manager", "management trainee")):
        return "Operations and management"
    return "Software and IT"


def infer_work_arrangement(title: str, location: str, description: str = "") -> str:
    text = f"{title} {location} {description[:200]}".lower()
    if "remote" in text or "work from home" in text or "wfh" in text:
        return "Remote"
    if "hybrid" in text:
        return "Hybrid"
    if "on-site" in text or "onsite" in text or "in-office" in text:
        return "Onsite"
    return "Unspecified"


def infer_experience(title: str, description: str = "") -> str:
    title_low = (title or "").lower()
    text = f"{title_low} {(description or '')[:400]}".lower()
    if any(
        k in text
        for k in (
            "intern",
            "fresher",
            "new grad",
            "graduate",
            "associate product",
            "junior product",
            "0-1",
            "0–1",
            "0-2",
            "0–2",
            "entry level",
            "entry-level",
        )
    ) or re.search(r"\bapm\b", title_low):
        return "0-2 years / Fresher"
    # Do not reject plain "Product Manager" / "Product Owner" titles just for containing "manager".
    is_senior_pm = any(
        k in title_low
        for k in ("senior", "sr.", "sr ", "staff", "principal", "lead", "group product", "head of", "director", "vp ")
    )
    if is_senior_pm or any(
        k in title_low
        for k in ("senior", "staff", "principal", "lead", "director", "vp ", "head of")
    ) or any(k in text for k in ("5+ years", "6+ years", "7+ years", "8+ years", "10+ years", "5+", "7+", "8+")):
        return "Experienced (3+ years)"
    if "manager" in title_low and not any(
        k in title_low for k in ("product manager", "program manager", "project manager", "account manager")
    ):
        return "Experienced (3+ years)"
    return "Unspecified"


def infer_employment_type(title: str, raw_type: str = "") -> str:
    text = f"{title} {raw_type}".lower()
    if "intern" in text:
        return "Internship"
    if "part-time" in text or "part time" in text:
        return "Part-time"
    if "contract" in text:
        return "Contract"
    if "full" in text:
        return "Full-time"
    return raw_type or "Unspecified"


def parse_greenhouse_payload(payload: dict[str, Any], source_name: str, employer_name: str) -> list[RawJob]:
    jobs: list[RawJob] = []
    for item in payload.get("jobs", []):
        title = (item.get("title") or "").strip()
        url = (item.get("absolute_url") or "").strip()
        if not title or not url:
            continue
        loc = ((item.get("location") or {}).get("name") or "Unspecified").strip()
        desc = strip_html(item.get("content"))
        jobs.append(
            RawJob(
                employer_name=employer_name or source_name,
                title=title,
                original_url=url,
                source_name=source_name,
                source_type="greenhouse",
                source_job_id=str(item.get("id", "")),
                description=desc,
                location=loc,
                work_arrangement=infer_work_arrangement(title, loc, desc),
                experience_requirement=infer_experience(title, desc),
                employment_type=infer_employment_type(title),
            )
        )
    return jobs


def parse_lever_payload(payload: list[dict[str, Any]], source_name: str, employer_name: str) -> list[RawJob]:
    jobs: list[RawJob] = []
    for item in payload:
        title = (item.get("text") or "").strip()
        url = (item.get("hostedUrl") or item.get("applyUrl") or "").strip()
        if not title or not url:
            continue
        cats = item.get("categories") or {}
        loc = (cats.get("location") or "Unspecified").strip()
        commitment = (cats.get("commitment") or "").strip()
        workplace = (item.get("workplaceType") or "").strip().title()
        desc = strip_html(item.get("descriptionPlain") or item.get("description"))
        jobs.append(
            RawJob(
                employer_name=employer_name or source_name,
                title=title,
                original_url=url,
                source_name=source_name,
                source_type="lever",
                source_job_id=str(item.get("id", "")),
                description=desc,
                location=loc,
                work_arrangement=workplace if workplace else infer_work_arrangement(title, loc, desc),
                experience_requirement=infer_experience(title, desc),
                employment_type=infer_employment_type(title, commitment),
            )
        )
    return jobs


def parse_ashby_payload(payload: dict[str, Any], source_name: str, employer_name: str) -> list[RawJob]:
    jobs: list[RawJob] = []
    for item in payload.get("jobs", []):
        title = (item.get("title") or "").strip()
        url = (item.get("jobUrl") or item.get("applyUrl") or "").strip()
        if not title or not url:
            continue
        loc = (item.get("location") or "Unspecified").strip()
        emp_type = (item.get("employmentType") or "").strip()
        desc = strip_html(item.get("descriptionPlain") or item.get("descriptionHtml"))
        jobs.append(
            RawJob(
                employer_name=employer_name or source_name,
                title=title,
                original_url=url,
                source_name=source_name,
                source_type="ashby",
                source_job_id=str(item.get("id", "")),
                description=desc,
                location=loc,
                work_arrangement="Remote" if item.get("isRemote") else infer_work_arrangement(title, loc, desc),
                experience_requirement=infer_experience(title, desc),
                employment_type=infer_employment_type(title, emp_type),
            )
        )
    return jobs


def _extract_rss_location(element: ET.Element) -> str:
    """Extract location from <region>, <location>, or <country> tags without fabricating 'India'."""
    candidates: dict[str, str] = {}
    for child in element:
        tag = child.tag.split("}", 1)[-1].lower()
        if tag in {"region", "location", "country"}:
            text = (child.text or "").strip()
            if text and tag not in candidates:
                candidates[tag] = text
    for key in ("region", "location", "country"):
        if key in candidates:
            return candidates[key]
    return "Remote / Check Listing"


def parse_rss_payload(xml_text: str, source_name: str, employer_name: str) -> list[RawJob]:
    jobs: list[RawJob] = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return jobs

    # Support RSS 2.0 <item> and Atom <entry>
    items = root.findall(".//item")
    if items:
        for item in items:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            desc = strip_html(item.findtext("description"))
            guid = (item.findtext("guid") or link).strip()
            if not title or not link:
                continue
            loc = _extract_rss_location(item)
            jobs.append(
                RawJob(
                    employer_name=employer_name or source_name,
                    title=title,
                    original_url=link,
                    source_name=source_name,
                    source_type="rss",
                    source_job_id=guid,
                    description=desc,
                    location=loc,
                    work_arrangement=infer_work_arrangement(title, loc, desc),
                    experience_requirement=infer_experience(title, desc),
                    employment_type=infer_employment_type(title),
                )
            )
        return jobs

    ns = {"atom": "http://www.w3.org/2005/Atom"}
    for entry in root.findall(".//atom:entry", ns):
        title = (entry.findtext("atom:title", default="", namespaces=ns) or "").strip()
        link_el = entry.find("atom:link", ns)
        link = link_el.attrib.get("href", "").strip() if link_el is not None else ""
        desc = strip_html(entry.findtext("atom:summary", default="", namespaces=ns))
        entry_id = (entry.findtext("atom:id", default=link, namespaces=ns) or "").strip()
        if not title or not link:
            continue
        loc = _extract_rss_location(entry)
        jobs.append(
            RawJob(
                employer_name=employer_name or source_name,
                title=title,
                original_url=link,
                source_name=source_name,
                source_type="rss",
                source_job_id=entry_id,
                description=desc,
                location=loc,
                work_arrangement=infer_work_arrangement(title, loc, desc),
                experience_requirement=infer_experience(title, desc),
                employment_type=infer_employment_type(title),
            )
        )
    return jobs


def get_sample_jobs() -> list[RawJob]:
    """Offline demo listings clearly marked as demo/sample so beginners can test safely."""
    return [
        RawJob(
            employer_name="DemoCloud India",
            title="Software Engineer Intern (Backend - Python)",
            original_url="https://example.com/careers/democloud-backend-intern",
            source_name="Sample Verified Feed (Offline Demo)",
            source_type="sample",
            source_job_id="demo-001",
            description="6-month backend internship working with Python, FastAPI, and SQL. Open to final-year B.E./B.Tech/BCA/MCA students. Demo record for testing Hiring Bhaiya.",
            location="Bengaluru",
            work_arrangement="Hybrid",
            experience_requirement="0-2 years / Fresher",
            employment_type="Internship",
            salary=None,
            eligibility_criteria="Final-year CS/IT students or 2026/2027 graduates",
            application_deadline=None,
        ),
        RawJob(
            employer_name="FinMetrics Labs",
            title="Junior Data Analyst (SQL & Power BI)",
            original_url="https://example.com/careers/finmetrics-junior-data-analyst",
            source_name="Sample Verified Feed (Offline Demo)",
            source_type="sample",
            source_job_id="demo-002",
            description="Entry-level analytics role building dashboards and automating weekly KPI reports. 0-1 years experience welcome. Demo record.",
            location="Pune",
            work_arrangement="Hybrid",
            experience_requirement="0-2 years / Fresher",
            employment_type="Full-time",
            salary=None,
            eligibility_criteria="Any graduate with SQL and spreadsheet fundamentals",
            application_deadline=None,
        ),
        RawJob(
            employer_name="PulseDigital Studio",
            title="Digital Marketing Executive (Fresher)",
            original_url="https://example.com/careers/pulsedigital-marketing-exec",
            source_name="Sample Verified Feed (Offline Demo)",
            source_type="sample",
            source_job_id="demo-003",
            description="Assist with SEO, social media calendars, and campaign reporting for consumer brands. Training provided. Demo record.",
            location="Mumbai",
            work_arrangement="Onsite",
            experience_requirement="0-2 years / Fresher",
            employment_type="Full-time",
            salary=None,
            eligibility_criteria="Graduates with strong written communication",
            application_deadline=None,
        ),
        RawJob(
            employer_name="NorthStar Commerce",
            title="Graduate Operations Trainee",
            original_url="https://example.com/careers/northstar-ops-trainee",
            source_name="Sample Verified Feed (Offline Demo)",
            source_type="sample",
            source_job_id="demo-004",
            description="12-month graduate programme rotating across supply chain, vendor coordination, and customer ops. Demo record.",
            location="Delhi NCR",
            work_arrangement="Onsite",
            experience_requirement="0-2 years / Fresher",
            employment_type="Full-time",
            salary=None,
            eligibility_criteria="0-2 years experience; strong Excel skills",
            application_deadline=None,
        ),
        RawJob(
            employer_name="PixelCraft Systems",
            title="UI/UX Design Intern (Remote)",
            original_url="https://example.com/careers/pixelcraft-uiux-intern",
            source_name="Sample Verified Feed (Offline Demo)",
            source_type="sample",
            source_job_id="demo-005",
            description="Remote design internship contributing to Figma wireframes, design tokens, and product microcopy. Portfolio link required. Demo record.",
            location="Pan-India remote",
            work_arrangement="Remote",
            experience_requirement="0-2 years / Fresher",
            employment_type="Internship",
            salary=None,
            eligibility_criteria="Students or freshers with a Figma portfolio",
            application_deadline=None,
        ),
    ]


def _is_disallowed_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return bool(
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_reserved
        or ip_obj.is_multicast
        or ip_obj.is_unspecified
    )


def _validate_public_https_url(raw_url: str) -> str:
    """Validate that an RSS URL or redirect target uses public HTTPS (SSRF guard)."""
    url = (raw_url or "").strip()
    parsed = urlparse(url)
    if parsed.scheme.lower() != "https":
        raise ValueError("RSS URL must use https://.")
    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise ValueError("RSS URL must include a valid hostname.")
    if hostname in {"localhost", "ip6-localhost", "ip6-loopback"} or hostname.endswith(
        (".localhost", ".local", ".internal")
    ):
        raise ValueError("SSRF safeguard: local or internal hostnames are not allowed.")

    try:
        ip_literal = ipaddress.ip_address(hostname)
    except ValueError:
        ip_literal = None

    if ip_literal is not None:
        if _is_disallowed_ip(ip_literal):
            raise ValueError("SSRF safeguard: private or non-public IP addresses are not allowed.")
        return url

    try:
        addr_info = socket.getaddrinfo(hostname, None)
        for item in addr_info:
            sockaddr = item[4]
            if not sockaddr:
                continue
            ip_str = sockaddr[0].split("%", 1)[0]
            try:
                resolved_ip = ipaddress.ip_address(ip_str)
                if _is_disallowed_ip(resolved_ip):
                    raise ValueError("SSRF safeguard: hostname resolves to a private or non-public IP address.")
            except ValueError as exc:
                if "SSRF safeguard" in str(exc):
                    raise
                continue
    except socket.gaierror:
        pass

    return url


def fetch_source_jobs(source: dict[str, Any], timeout: int | None = None) -> tuple[list[RawJob], str | None]:
    """Fetch jobs from a single configured source adapter. Returns (jobs, error_message)."""
    stype = source["source_type"]
    bid = (source["board_identifier"] or "").strip()
    name = source["name"]
    employer = source.get("employer_name") or name
    timeout_sec = timeout or settings.job_http_timeout_seconds

    if stype == "sample":
        return get_sample_jobs(), None

    if not settings.enable_live_discovery:
        return [], None

    headers = {"User-Agent": "HiringBhaiyaJobEngine/1.0 (+public-job-discovery)"}

    try:
        with httpx.Client(timeout=timeout_sec, follow_redirects=(stype != "rss"), headers=headers) as client:
            if stype == "greenhouse":
                url = f"https://boards-api.greenhouse.io/v1/boards/{bid}/jobs?content=true"
                resp = client.get(url)
                resp.raise_for_status()
                return parse_greenhouse_payload(resp.json(), name, employer), None

            if stype == "lever":
                url = f"https://api.lever.co/v0/postings/{bid}?mode=json"
                resp = client.get(url)
                resp.raise_for_status()
                data = resp.json()
                if isinstance(data, list):
                    return parse_lever_payload(data, name, employer), None
                return [], f"Unexpected Lever payload format for {bid}"

            if stype == "ashby":
                url = f"https://api.ashbyhq.com/posting-api/job-board/{bid}?includeCompensation=true"
                resp = client.get(url)
                resp.raise_for_status()
                return parse_ashby_payload(resp.json(), name, employer), None

            if stype == "rss":
                current_url = _validate_public_https_url(bid)
                for _ in range(5):
                    resp = client.get(current_url)
                    if resp.is_redirect:
                        location = resp.headers.get("location") or resp.headers.get("Location") or ""
                        if not location:
                            return [], f"Empty redirect location from {name}"
                        current_url = _validate_public_https_url(urljoin(current_url, location))
                        continue
                    resp.raise_for_status()
                    return parse_rss_payload(resp.text, name, employer), None
                return [], f"Too many redirects from {name}"

            return [], f"Unsupported source type: {stype}"
    except ValueError as exc:
        return [], f"Blocked unsafe RSS URL/redirect for {name}: {exc}"
    except httpx.HTTPStatusError as exc:
        return [], f"HTTP {exc.response.status_code} from {name}: {exc.request.url}"
    except httpx.RequestError as exc:
        return [], f"Network error from {name}: {exc}"
    except Exception as exc:  # pragma: no cover - defensive
        return [], f"Parse error from {name}: {exc}"


_INDIA_WORD_RE = re.compile(r"\bindia\b")
_NON_INDIA_WORD_RE = re.compile(r"\b(?:us|usa|emea)\b")

CITY_ALIASES: dict[str, tuple[str, ...]] = {
    "bengaluru": ("bengaluru", "bangalore"),
    "mumbai": ("mumbai", "bombay"),
    "delhi ncr": ("delhi", "ncr", "gurgaon", "gurugram", "noida", "new delhi"),
    "other indian cities": (
        "chennai",
        "kolkata",
        "ahmedabad",
        "jaipur",
        "kochi",
        "chandigarh",
        "indore",
        "coimbatore",
    ),
}

NON_INDIA_REMOTE_RESTRICTIONS = (
    "us only",
    "usa only",
    "united states only",
    "u.s. only",
    "united states",
    "remote, us",
    "remote - us",
    "remote (us)",
    "remote, usa",
    "remote - usa",
    "remote (usa)",
    "north america only",
    "north america",
    "eu only",
    "europe only",
    "emea only",
    "remote - emea",
    "remote, emea",
    "remote (emea)",
    "uk only",
    "remote - uk",
    "remote, uk",
    "remote (uk)",
    "canada only",
    "latam only",
)


def matches_filters(
    job: RawJob,
    category: str,
    selected_categories: list[str],
    selected_locations: list[str],
    experience_filter: str = "",
) -> bool:
    """Filter discovered jobs conservatively so relevant fresher/India roles are kept."""
    if selected_categories and category not in selected_categories:
        return False

    if selected_locations:
        job_loc = (job.location or "").strip().lower()
        work_arr = (job.work_arrangement or "").strip().lower()
        loc_text = f"{job_loc} {work_arr}".strip()
        has_india = bool(_INDIA_WORD_RE.search(loc_text))
        location_ok = False
        for loc in selected_locations:
            low = loc.strip().lower()
            if not low:
                continue
            if low == "pan-india remote":
                if has_india:
                    location_ok = True
                    break
                is_global_remote = (
                    any(k in job_loc for k in ("remote", "anywhere", "worldwide"))
                    or (job_loc in {"", "unspecified"} and "remote" in work_arr)
                )
                is_non_india_only = (
                    any(r in loc_text for r in NON_INDIA_REMOTE_RESTRICTIONS)
                    or bool(_NON_INDIA_WORD_RE.search(loc_text))
                )
                if is_global_remote and not is_non_india_only:
                    location_ok = True
                    break
            elif low == "global / outside india (remote)":
                is_any_remote = (
                    any(k in job_loc for k in ("remote", "anywhere", "worldwide", "distributed", "global"))
                    or "remote" in work_arr
                )
                if is_any_remote:
                    location_ok = True
                    break
            elif low == "outside india (all locations)":
                if not has_india or any(
                    k in loc_text for k in ("remote", "global", "worldwide", "us", "usa", "uk", "europe", "emea", "apac", "canada", "singapore", "dubai")
                ):
                    location_ok = True
                    break
            elif low == "other indian cities":
                if has_india or any(
                    re.search(rf"\b{re.escape(alias)}\b", loc_text) for alias in CITY_ALIASES[low]
                ):
                    location_ok = True
                    break
            elif low in CITY_ALIASES:
                if any(re.search(rf"\b{re.escape(alias)}\b", loc_text) for alias in CITY_ALIASES[low]):
                    location_ok = True
                    break
            elif re.search(rf"\b{re.escape(low)}\b", loc_text):
                location_ok = True
                break
        if not location_ok:
            return False

    if experience_filter and experience_filter.lower() in {"0-2 years", "fresher", "0-2 years / fresher"}:
        if "experienced (3+" in job.experience_requirement.lower():
            return False

    return True
