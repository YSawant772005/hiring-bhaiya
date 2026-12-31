"""Job verification, URL normalisation, and deduplication service.

Design principles:
- A working URL alone does NOT prove a job is still open.
- Keep uncertain listings OUT of the publish-ready queue.
- Clearly distinguish: confirmed | partially_verified | uncertain.
- Detect obvious expired/closed phrasing when checking pages or descriptions.
"""

from __future__ import annotations

import hashlib
import re
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import httpx

TRACKING_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "gh_src",
    "lever-source",
    "ref",
    "source",
    "fbclid",
    "gclid",
}

TRUSTED_ATS_DOMAINS = (
    "greenhouse.io",
    "lever.co",
    "ashbyhq.com",
    "workdayjobs.com",
    "smartrecruiters.com",
)

EXPIRED_PATTERNS = (
    "no longer accepting applications",
    "this job has closed",
    "this position has been filled",
    "job expired",
    "role is no longer available",
    "posting has expired",
)


def normalize_url(url: str) -> str:
    """Strip tracking parameters, fragments, and trailing slashes for dedup."""
    raw = (url or "").strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    scheme = (parsed.scheme or "https").lower()
    netloc = parsed.netloc.lower()
    if netloc.startswith("www."):
        netloc = netloc[4:]
    path = parsed.path.rstrip("/") or "/"
    filtered_q = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if k.lower() not in TRACKING_PARAMS
    ]
    query = urlencode(sorted(filtered_q))
    return urlunparse((scheme, netloc, path, "", query, ""))


def _slug(text: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()
    return re.sub(r"\s+", "-", cleaned)


def build_dedup_key(employer: str, title: str, location: str, source_job_id: str = "") -> str:
    """Deterministic key combining employer, title, and normalized location."""
    base = f"{_slug(employer)}|{_slug(title)}|{_slug(location)}"
    digest = hashlib.sha256(base.encode("utf-8")).hexdigest()[:16]
    return f"{digest}"


def is_trusted_source_url(url: str) -> bool:
    host = urlparse(normalize_url(url)).netloc.lower()
    return any(host == d or host.endswith(f".{d}") for d in TRUSTED_ATS_DOMAINS)


def has_expired_evidence(text: str) -> bool:
    low = (text or "").lower()
    return any(pat in low for pat in EXPIRED_PATTERNS)


def check_application_link(url: str, timeout: int = 8) -> tuple[str, str]:
    """Perform a lightweight GET/HEAD check on an application URL.

    Returns (link_status, note). link_status is one of: ok | dead | error | unchecked.
    """
    norm = normalize_url(url)
    if not norm.startswith(("http://", "https://")):
        return "error", "Invalid URL scheme."
    if "example.com" in urlparse(norm).netloc:
        return "unchecked", "Demo/sample URL skipped from live HTTP check."

    headers = {"User-Agent": "HiringBhaiyaLinkChecker/1.0"}
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True, headers=headers) as client:
            resp = client.head(norm)
            if resp.status_code in (405, 403):
                resp = client.get(norm)
            if resp.status_code in (404, 410):
                return "dead", f"Returned HTTP {resp.status_code} (likely removed/expired)."
            if 200 <= resp.status_code < 400:
                body_snippet = ""
                if resp.request.method == "GET":
                    body_snippet = resp.text[:4000]
                    if has_expired_evidence(body_snippet):
                        return "dead", "Page text indicates the role is closed or expired."
                return "ok", f"HTTP {resp.status_code} reachable (note: URL reachability alone does not guarantee open status)."
            return "error", f"Unexpected HTTP {resp.status_code}."
    except httpx.RequestError as exc:
        return "error", f"Link check failed: {exc}"


def classify_verification(
    source_type: str,
    original_url: str,
    employer_name: str,
    title: str,
    description: str,
    link_status: str = "unchecked",
) -> tuple[str, str, str]:
    """Return (verification_status, listing_status, notes).

    verification_status:
      - confirmed:           Trusted ATS API / verified feed + complete core fields + no expiry signal
      - partially_verified:  Legitimate source or sample demo, missing some checks/details
      - uncertain:           Missing key info, dead/errored link, or unverified source
    """
    notes: list[str] = []

    if not employer_name.strip() or not title.strip() or not original_url.strip():
        return "uncertain", "uncertain", "Missing core employer, title, or original application URL."

    if has_expired_evidence(description):
        return "uncertain", "expired", "Description contains closed/expired wording."

    if link_status == "dead":
        return "uncertain", "expired", "Application link returned 404/410 or expired notice."

    if source_type == "sample":
        notes.append("Built-in demo/sample listing (not a live employer post).")
        return "partially_verified", "active", " ".join(notes)

    if link_status == "error":
        return "uncertain", "uncertain", "Application link check failed or returned an error."

    is_https = original_url.strip().lower().startswith("https://")
    if not is_https:
        return "uncertain", "uncertain", "Application URL must use HTTPS to pass verification."

    has_desc = len((description or "").strip()) >= 40
    if source_type in {"greenhouse", "lever", "ashby"} and has_desc:
        if is_trusted_source_url(original_url) and link_status in {"ok", "unchecked"}:
            notes.append(f"Direct from official {source_type.title()} public board API.")
            if link_status == "ok":
                notes.append("Application URL responded HTTP 200/3xx.")
            else:
                notes.append("Link HTTP check pending/skipped.")
            return "confirmed", "active", " ".join(notes)

        if link_status == "ok":
            notes.append(
                f"Direct from official {source_type.title()} public board API (custom employer career domain). "
                "Application URL responded HTTP 200/3xx."
            )
            return "confirmed", "active", " ".join(notes)

        if link_status == "unchecked":
            notes.append(
                f"Direct from official {source_type.title()} public board API (custom employer career domain). "
                "Link HTTP check pending/skipped."
            )
            return "partially_verified", "active", " ".join(notes)

    if source_type == "rss":
        notes.append("From public RSS/Atom feed; manual check recommended before publishing.")
        return "partially_verified", "active", " ".join(notes)

    notes.append("Source or description incomplete; keep out of publish-ready queue until reviewed.")
    return "uncertain", "uncertain", " ".join(notes)


def is_publish_eligible(verification_status: str, listing_status: str) -> bool:
    """Return True iff the listing is verified enough and active for the publish-ready draft queue."""
    return verification_status in {"confirmed", "partially_verified"} and listing_status == "active"
