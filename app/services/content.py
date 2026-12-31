"""Hiring Bhaiya brand-voice LinkedIn content generator.

Supports:
- job_post:            Individual job announcement
- daily_roundup:       Daily job roundup
- internship_roundup:  Internship roundup
- hiring_drive:        Off-campus / hiring drive announcement
- career_tip:          Actionable career advice for freshers
- resume_guide:        Resume & interview guidance
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from app.config import BASE_DIR, settings
from app.database import get_conn
from app.services.ai_providers import generate_text
from app.services.graphics import generate_job_post_card, generate_roundup_card

BRAND_HASHTAGS = "#HiringBhaiya #FreshersIndia #JobsForFreshers #InternshipsIndia #EntryLevelJobs #EarlyCareer"
GENERATED_DIR = BASE_DIR / "data" / "generated"

_ROUNDUP_LINE_RE = re.compile(r"^\s*\d+\.\s+(.+?)\s+at\s+([^(]+?)(?:\s*\(.*)?$")
_NUMBERED_LINE_RE = re.compile(r"^\s*\d+\.\s+(.+)$")


def get_generated_dir() -> Path:
    """Resolve and ensure the generated graphics directory under settings.data_dir."""
    out_dir = Path(settings.data_dir) / "generated"
    out_dir.mkdir(parents=True, exist_ok=True)
    return out_dir


def _safe_filename(prefix: str, item_id: int | str) -> Path:
    out_dir = get_generated_dir()
    slug = re.sub(r"[^a-z0-9-]+", "-", f"{prefix}-{item_id}".lower()).strip("-")
    return out_dir / f"{slug}.png"


def _verification_badge_label(verification_status: str | None) -> str:
    return {
        "confirmed": "Verified Source",
        "partially_verified": "Demo / Partially Verified",
        "uncertain": "Needs Review",
    }.get(verification_status or "uncertain", "Needs Review")


def _build_job_template(job: dict[str, Any]) -> dict[str, str]:
    employer = job["employer_name"]
    title = job["title"]
    location = job.get("location") or "India"
    work_mode = job.get("work_arrangement") or "Unspecified"
    exp = job.get("experience_requirement") or "Unspecified"
    emp_type = job.get("employment_type") or "Unspecified"
    url = job["original_url"]
    source = job.get("source_name") or "Employer Career Source"

    lines = [
        f"New opportunity alert: {title} at {employer}!",
        "",
        f"Role: {title}",
        f"Employer: {employer}",
        f"Location: {location}",
        f"Work mode: {work_mode}",
        f"Experience: {exp}",
        f"Type: {emp_type}",
    ]
    if job.get("salary"):
        lines.append(f"Compensation: {job['salary']}")
    if job.get("eligibility_criteria"):
        lines.append(f"Eligibility: {job['eligibility_criteria']}")
    if job.get("application_deadline"):
        lines.append(f"Deadline: {job['application_deadline']}")

    lines += [
        "",
        "Apply directly on the official source link below:",
        url,
        "",
        "Before you apply: review the full role description on the employer's page to make sure it fits your skills and graduation timeline.",
        "",
        f"Source: {source}",
    ]

    return {
        "headline": f"{employer} is hiring: {title}",
        "caption": "\n".join(lines),
        "hashtags": BRAND_HASHTAGS,
        "cta": "Apply using the official employer link above and share this with a friend who might be a good fit.",
        "source_attribution": f"Source: {source} (applications handled directly by {employer})",
        "graphic_brief": f"1080x1080 Navy/Yellow Hiring Bhaiya job card showing '{title}' at '{employer}', location '{location}', and verification status badge.",
    }


def generate_job_draft(job: dict[str, Any], idempotency_key: str | None = None) -> dict[str, Any]:
    """Generate a LinkedIn draft + local PNG card for a single job listing."""
    tpl = _build_job_template(job)

    prompt = (
        "Write a friendly, clear, helpful LinkedIn post for Indian students and freshers from the brand 'Hiring Bhaiya'. "
        "Do NOT invent salary, deadline, or eligibility details that are not listed below. Do NOT use fake urgency ('HURRY', 'APPLY IN 5 MIN').\n\n"
        f"Job Details:\n"
        f"- Employer: {job['employer_name']}\n"
        f"- Title: {job['title']}\n"
        f"- Location: {job.get('location')}\n"
        f"- Work Mode: {job.get('work_arrangement')}\n"
        f"- Experience: {job.get('experience_requirement')}\n"
        f"- Employment Type: {job.get('employment_type')}\n"
        f"- Salary: {job.get('salary') or 'Not specified (do not invent)'}\n"
        f"- Eligibility: {job.get('eligibility_criteria') or 'Not specified (do not invent)'}\n"
        f"- Deadline: {job.get('application_deadline') or 'Not specified (do not invent)'}\n"
        f"- Original Apply URL: {job['original_url']}\n"
        f"- Source: {job.get('source_name')}\n\n"
        "Return ONLY valid JSON with keys: headline, caption, hashtags, cta."
    )

    ai_res = generate_text(prompt, fallback_text=json.dumps(tpl))
    parsed = tpl
    if ai_res.provider != "template":
        try:
            raw = ai_res.text.strip()
            if raw.startswith("```"):
                raw = re.sub(r"^```(?:json)?|```$", "", raw, flags=re.MULTILINE).strip()
            data = json.loads(raw)
            if isinstance(data, dict) and data.get("caption"):
                parsed = {
                    "headline": data.get("headline") or tpl["headline"],
                    "caption": data["caption"],
                    "hashtags": data.get("hashtags") or tpl["hashtags"],
                    "cta": data.get("cta") or tpl["cta"],
                    "source_attribution": tpl["source_attribution"],
                    "graphic_brief": tpl["graphic_brief"],
                }
                if job["original_url"] not in parsed["caption"]:
                    parsed["caption"] = f"{parsed['caption'].strip()}\n\nApply here: {job['original_url']}"
        except Exception:
            parsed = tpl

    vlabel = _verification_badge_label(job.get("verification_status", "uncertain"))

    card_path = _safe_filename("job", job.get("id", "preview"))
    generate_job_post_card(
        card_path,
        role_title=job["title"],
        employer=job["employer_name"],
        location=job.get("location") or "India",
        experience=job.get("experience_requirement") or "0–2 Years",
        employment_type=job.get("employment_type") or "Full-time",
        work_mode=job.get("work_arrangement") or "Hybrid / Onsite",
        verification_label=vlabel,
    )

    return {
        "job_id": job.get("id"),
        "post_type": "job_post",
        "headline": parsed["headline"],
        "caption": parsed["caption"],
        "hashtags": parsed["hashtags"],
        "cta": parsed["cta"],
        "source_attribution": parsed["source_attribution"],
        "graphic_brief": parsed["graphic_brief"],
        "graphic_path": f"/generated/{card_path.name}",
        "original_url": job["original_url"],
        "verification_status": job.get("verification_status", "uncertain"),
        "source_name": job.get("source_name", ""),
        "ai_provider": ai_res.provider,
        "ai_model": ai_res.model,
        "idempotency_key": idempotency_key,
        "warning": ai_res.warning,
    }


def generate_roundup_draft(
    jobs: list[dict[str, Any]],
    post_type: str = "daily_roundup",
    topic: str | None = None,
) -> dict[str, Any]:
    """Generate a roundup, hiring drive, career tip, or resume guide draft."""
    if post_type == "career_tip":
        subject = topic or "How freshers can stand out without prior full-time experience"
        return {
            "job_id": None,
            "post_type": "career_tip",
            "headline": subject,
            "caption": (
                f"{subject}\n\n"
                "1. Show 2–3 real projects with a short README explaining the problem, what you built, and what broke.\n"
                "2. Tailor your top 3 resume bullets to the exact job description keywords — honestly.\n"
                "3. Apply directly on the employer's official career page first.\n"
                "4. Track every application in a simple sheet: company, role, link, date applied, follow-up.\n\n"
                "You don't need 100 applications a day. Ten focused, honest applications beat a hundred blind clicks."
            ),
            "hashtags": "#HiringBhaiya #CareerTips #FreshersIndia #JobSearchTips #EarlyCareer",
            "cta": "Save this checklist for your next application batch — and share it with a friend preparing for placements.",
            "source_attribution": "Original content by Hiring Bhaiya",
            "graphic_brief": "Navy/Yellow checklist card titled '4 Simple Moves That Help Freshers Stand Out'.",
            "graphic_path": "/static/assets/template-roundup-post.png",
            "original_url": "",
            "verification_status": "confirmed",
            "source_name": "Hiring Bhaiya Editorial",
            "ai_provider": "template",
            "ai_model": "local-template-v1",
            "idempotency_key": None,
            "warning": "",
        }

    if post_type == "resume_guide":
        subject = topic or "5 quick resume checks before you hit Apply"
        return {
            "job_id": None,
            "post_type": "resume_guide",
            "headline": subject,
            "caption": (
                f"{subject}\n\n"
                "1. One clean page for 0–2 years of experience.\n"
                "2. File name: FirstName_LastName_Role_Resume.pdf.\n"
                "3. Working links to GitHub, LinkedIn, or portfolio.\n"
                "4. Start bullets with action verbs + tools used + concrete outcome.\n"
                "5. Zero typos in your email, phone number, or college name.\n\n"
                "Clear, skimmable resumes get read faster."
            ),
            "hashtags": "#HiringBhaiya #ResumeTips #InterviewPrep #FreshersIndia #PlacementPrep",
            "cta": "Bookmark this before updating your resume this weekend.",
            "source_attribution": "Original content by Hiring Bhaiya",
            "graphic_brief": "Clean Navy/Yellow 5-point resume checklist graphic.",
            "graphic_path": "/static/assets/template-roundup-post.png",
            "original_url": "",
            "verification_status": "confirmed",
            "source_name": "Hiring Bhaiya Editorial",
            "ai_provider": "template",
            "ai_model": "local-template-v1",
            "idempotency_key": None,
            "warning": "",
        }

    # Roundup / hiring drive
    title_map = {
        "internship_roundup": "Internship Roundup for Students & Freshers",
        "hiring_drive": "Off-Campus & Entry-Level Hiring Drive Picks",
        "daily_roundup": "Daily Job & Internship Roundup",
    }
    headline = topic or title_map.get(post_type, "Daily Job Roundup")
    selected = jobs[:5]
    bullets_for_card = [f"{j['employer_name']} — {j['title']}" for j in selected[:4]]
    lines = [f"{headline} — Hiring Bhaiya", ""]
    if not selected:
        lines.append("No verified roles selected yet. Run the Daily Job Hunt first to populate this roundup.")
    else:
        for i, j in enumerate(selected, start=1):
            lines.append(
                f"{i}. {j['title']} at {j['employer_name']} ({j.get('location', 'India')}, {j.get('employment_type', 'Role')})"
            )
            lines.append(f"   Apply: {j['original_url']}")
            lines.append("")
        lines.append("All applications and hiring decisions are handled directly by the respective employers.")

    sig_parts = [post_type, headline] + [
        str(j.get("dedup_key") or j.get("normalized_url") or j.get("original_url") or j.get("title") or "")
        for j in selected
    ]
    hash8 = hashlib.sha256("|".join(sig_parts).encode("utf-8")).hexdigest()[:8]
    card_path = _safe_filename(post_type, f"{len(selected)}-{hash8}")
    generate_roundup_card(
        card_path,
        headline=headline,
        bullets=bullets_for_card or None,
        date_label="HIRING BHAIYA PICKS",
    )

    return {
        "job_id": None,
        "post_type": post_type,
        "headline": headline,
        "caption": "\n".join(lines).strip(),
        "hashtags": BRAND_HASHTAGS,
        "cta": "Save this roundup and apply directly through the official links listed above.",
        "source_attribution": "Compiled from official employer boards and permitted public feeds",
        "graphic_brief": f"1080x1080 Navy/Yellow Hiring Bhaiya roundup card: '{headline}'.",
        "graphic_path": f"/generated/{card_path.name}",
        "original_url": selected[0]["original_url"] if selected else "",
        "verification_status": "partially_verified" if any(j.get("source_type") == "sample" for j in selected) else "confirmed",
        "source_name": "Multi-source roundup",
        "ai_provider": "template",
        "ai_model": "local-template-v1",
        "idempotency_key": None,
        "warning": "",
    }


def _extract_roundup_bullets(caption: str) -> list[str]:
    bullets: list[str] = []
    for line in (caption or "").splitlines():
        m = _ROUNDUP_LINE_RE.match(line)
        if m:
            title, employer = m.group(1).strip(), m.group(2).strip()
            bullets.append(f"{employer} — {title}")
        else:
            m2 = _NUMBERED_LINE_RE.match(line)
            if m2:
                bullets.append(m2.group(1).strip())
        if len(bullets) >= 4:
            break
    return bullets


def ensure_draft_graphic(draft_row: dict[str, Any]) -> Path | None:
    """Ensure a draft's /generated/<filename>.png card exists, regenerating deterministically if missing."""
    graphic_path = (draft_row.get("graphic_path") or "").strip()
    if not graphic_path.startswith("/generated/"):
        return None

    rel = graphic_path[len("/generated/"):]
    filename = Path(rel).name
    if filename != rel or not re.fullmatch(r"[a-z0-9._-]+\.png", filename):
        return None

    target_path = get_generated_dir() / filename
    if target_path.exists():
        return target_path

    post_type = (draft_row.get("post_type") or "").strip()
    job_id = draft_row.get("job_id")

    if post_type == "job_post" or job_id:
        job_dict: dict[str, Any] | None = None
        if job_id:
            with get_conn() as conn:
                job_row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
                if job_row:
                    job_dict = dict(job_row)

        if job_dict:
            vlabel = _verification_badge_label(job_dict.get("verification_status"))
            return generate_job_post_card(
                target_path,
                role_title=job_dict["title"],
                employer=job_dict["employer_name"],
                location=job_dict.get("location") or "India",
                experience=job_dict.get("experience_requirement") or "0–2 Years",
                employment_type=job_dict.get("employment_type") or "Full-time",
                work_mode=job_dict.get("work_arrangement") or "Hybrid / Onsite",
                verification_label=vlabel,
            )

        headline = (draft_row.get("headline") or "").strip()
        if " is hiring: " in headline:
            employer, role_title = headline.split(" is hiring: ", 1)
        else:
            employer = draft_row.get("source_name") or "Hiring Bhaiya"
            role_title = headline or "Job Opportunity"
        vlabel = _verification_badge_label(draft_row.get("verification_status"))
        return generate_job_post_card(
            target_path,
            role_title=role_title.strip(),
            employer=employer.strip(),
            location="India",
            experience="0–2 Years",
            employment_type="Full-time",
            work_mode="Hybrid / Onsite",
            verification_label=vlabel,
        )

    bullets = _extract_roundup_bullets(draft_row.get("caption") or "")
    return generate_roundup_card(
        target_path,
        headline=(draft_row.get("headline") or "Daily Job Roundup").strip(),
        bullets=bullets or None,
        date_label="HIRING BHAIYA PICKS",
    )
