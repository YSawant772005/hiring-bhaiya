"""Optional state snapshot export/import and GitHub Gist sync.

Enables ephemeral free-tier cloud containers (and GitHub Actions cron runs) to
persist and restore job_sources, jobs, content_drafts, runs, and non-secret
app_settings with deterministic job_id remapping and publish-precedence merge rules.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx

from app.config import settings
from app.database import SCHEMA_VERSION, get_conn, utc_now_iso
from app.services.verification import normalize_url

logger = logging.getLogger(__name__)

GIST_API_BASE = "https://api.github.com/gists"
GIST_FILENAME = "hiring_bhaiya_state.json"

EXCLUDED_SETTINGS = {
    "gemini_api_key_override",
    "openrouter_api_key_override",
    "linkedin_oauth_state",
    "linkedin_tokens",
}

PUBLISH_RANK = {
    "not_published": 0,
    "failed": 1,
    "manual_published": 2,
    "api_published": 3,
}

_JOB_GRAPHIC_RE = re.compile(r"^/generated/job-\d+\.png$")


def export_state_dict() -> dict[str, Any]:
    """Export database state for backup/sync without leaking API keys or OAuth tokens."""
    with get_conn() as conn:
        job_sources = [dict(r) for r in conn.execute("SELECT * FROM job_sources ORDER BY id").fetchall()]
        jobs = [dict(r) for r in conn.execute("SELECT * FROM jobs ORDER BY id").fetchall()]
        drafts = [
            dict(r)
            for r in conn.execute(
                """
                SELECT d.*,
                       j.dedup_key AS job_dedup_key,
                       j.normalized_url AS job_normalized_url
                FROM content_drafts d
                LEFT JOIN jobs j ON d.job_id = j.id
                ORDER BY d.id
                """
            ).fetchall()
        ]
        runs = [dict(r) for r in conn.execute("SELECT * FROM runs ORDER BY started_at DESC").fetchall()]
        setting_rows = conn.execute("SELECT key, value_json FROM app_settings ORDER BY key").fetchall()

    app_settings: dict[str, Any] = {}
    for row in setting_rows:
        key = row["key"]
        if key in EXCLUDED_SETTINGS:
            continue
        try:
            app_settings[key] = json.loads(row["value_json"])
        except Exception:
            app_settings[key] = row["value_json"]

    return {
        "schema_version": SCHEMA_VERSION,
        "exported_at": utc_now_iso(),
        "job_sources": job_sources,
        "jobs": jobs,
        "content_drafts": drafts,
        "runs": runs,
        "app_settings": app_settings,
    }


def import_state_dict(payload: dict[str, Any]) -> dict[str, int]:
    """Import state snapshot deterministically with ID remapping and merge precedence."""
    now = utc_now_iso()
    counts = {
        "job_sources": 0,
        "jobs": 0,
        "content_drafts": 0,
        "runs": 0,
        "app_settings": 0,
    }

    with get_conn() as conn:
        # 1. Upsert job_sources by (source_type, board_identifier)
        for src in payload.get("job_sources") or []:
            stype = (src.get("source_type") or "").strip()
            bid = (src.get("board_identifier") or "").strip()
            if not stype or not bid:
                continue
            conn.execute(
                """
                INSERT INTO job_sources(
                    name, source_type, board_identifier, employer_name, enabled,
                    notes, last_fetched_at, last_status, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(source_type, board_identifier) DO UPDATE SET
                    name = excluded.name,
                    employer_name = excluded.employer_name,
                    enabled = excluded.enabled,
                    notes = excluded.notes,
                    last_fetched_at = CASE
                        WHEN excluded.last_fetched_at IS NOT NULL
                             AND (job_sources.last_fetched_at IS NULL OR excluded.last_fetched_at > job_sources.last_fetched_at)
                        THEN excluded.last_fetched_at
                        ELSE job_sources.last_fetched_at
                    END,
                    last_status = CASE
                        WHEN excluded.last_fetched_at IS NOT NULL
                             AND (job_sources.last_fetched_at IS NULL OR excluded.last_fetched_at > job_sources.last_fetched_at)
                        THEN excluded.last_status
                        ELSE job_sources.last_status
                    END
                """,
                (
                    src.get("name") or bid,
                    stype,
                    bid,
                    src.get("employer_name") or "",
                    1 if src.get("enabled", 1) else 0,
                    src.get("notes") or "",
                    src.get("last_fetched_at"),
                    src.get("last_status") or "never",
                    src.get("created_at") or now,
                ),
            )
            counts["job_sources"] += 1

        # 2. Upsert jobs by normalized_url / dedup_key and build lookup maps
        dedup_to_id: dict[str, int] = {}
        url_to_id: dict[str, int] = {}
        for row in conn.execute("SELECT id, dedup_key, normalized_url FROM jobs").fetchall():
            if row["dedup_key"]:
                dedup_to_id[row["dedup_key"]] = int(row["id"])
            if row["normalized_url"]:
                url_to_id[row["normalized_url"]] = int(row["id"])

        for job in payload.get("jobs") or []:
            orig_url = (job.get("original_url") or "").strip()
            norm_url = (job.get("normalized_url") or normalize_url(orig_url)).strip()
            dedup_key = (job.get("dedup_key") or "").strip()
            if not orig_url or not dedup_key:
                continue

            local_id = url_to_id.get(norm_url) or dedup_to_id.get(dedup_key)
            if local_id is not None:
                local_row = conn.execute("SELECT last_checked_at FROM jobs WHERE id = ?", (local_id,)).fetchone()
                local_checked = (local_row["last_checked_at"] if local_row else "") or ""
                incoming_checked = (job.get("last_checked_at") or "") or ""
                if incoming_checked > local_checked:
                    conn.execute(
                        """
                        UPDATE jobs
                        SET link_status = ?,
                            verification_status = ?,
                            verification_notes = ?,
                            listing_status = ?,
                            salary = COALESCE(?, salary),
                            eligibility_criteria = COALESCE(?, eligibility_criteria),
                            application_deadline = COALESCE(?, application_deadline),
                            last_checked_at = ?
                        WHERE id = ?
                        """,
                        (
                            job.get("link_status") or "unchecked",
                            job.get("verification_status") or "uncertain",
                            job.get("verification_notes") or "",
                            job.get("listing_status") or "active",
                            job.get("salary"),
                            job.get("eligibility_criteria"),
                            job.get("application_deadline"),
                            incoming_checked,
                            local_id,
                        ),
                    )
            else:
                cur = conn.execute(
                    """
                    INSERT INTO jobs (
                        employer_name, title, description, category, location, work_arrangement,
                        experience_requirement, employment_type, salary, eligibility_criteria,
                        application_deadline, original_url, normalized_url, source_name,
                        source_type, source_job_id, dedup_key, is_duplicate, duplicate_of_id,
                        verification_status, verification_notes, link_status, listing_status,
                        discovered_at, last_checked_at, run_id
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        job.get("employer_name") or "Unknown",
                        job.get("title") or "Untitled Role",
                        job.get("description") or "",
                        job.get("category") or "Internships and graduate programmes",
                        job.get("location") or "India",
                        job.get("work_arrangement") or "Unspecified",
                        job.get("experience_requirement") or "Unspecified",
                        job.get("employment_type") or "Unspecified",
                        job.get("salary"),
                        job.get("eligibility_criteria"),
                        job.get("application_deadline"),
                        orig_url,
                        norm_url,
                        job.get("source_name") or "",
                        job.get("source_type") or "sample",
                        job.get("source_job_id") or "",
                        dedup_key,
                        int(job.get("is_duplicate") or 0),
                        job.get("duplicate_of_id"),
                        job.get("verification_status") or "uncertain",
                        job.get("verification_notes") or "",
                        job.get("link_status") or "unchecked",
                        job.get("listing_status") or "active",
                        job.get("discovered_at") or now,
                        job.get("last_checked_at") or now,
                        job.get("run_id"),
                    ),
                )
                local_id = int(cur.lastrowid)

            dedup_to_id[dedup_key] = local_id
            if norm_url:
                url_to_id[norm_url] = local_id
            counts["jobs"] += 1

        # 3. Upsert content_drafts with job_id remapping and merge precedence
        for draft in payload.get("content_drafts") or []:
            j_dedup = (draft.get("job_dedup_key") or "").strip()
            j_norm_url = (draft.get("job_normalized_url") or "").strip()
            orig_url = (draft.get("original_url") or "").strip()

            local_job_id: int | None = None
            if j_dedup and j_dedup in dedup_to_id:
                local_job_id = dedup_to_id[j_dedup]
            elif j_norm_url and j_norm_url in url_to_id:
                local_job_id = url_to_id[j_norm_url]
            elif orig_url and normalize_url(orig_url) in url_to_id and draft.get("post_type") == "job_post":
                local_job_id = url_to_id[normalize_url(orig_url)]
            elif draft.get("job_id") is not None and not j_dedup and not j_norm_url:
                exists_job = conn.execute("SELECT id FROM jobs WHERE id = ?", (draft["job_id"],)).fetchone()
                if exists_job:
                    local_job_id = int(exists_job["id"])

            idem_key = draft.get("idempotency_key")
            if local_job_id is not None and isinstance(idem_key, str) and idem_key.startswith("job-post-"):
                idem_key = f"job-post-{local_job_id}"

            graphic_path = (draft.get("graphic_path") or "").strip()
            if local_job_id is not None and _JOB_GRAPHIC_RE.match(graphic_path):
                graphic_path = f"/generated/job-{local_job_id}.png"

            post_type = draft.get("post_type") or "job_post"
            headline = draft.get("headline") or ""

            local_row = None
            if idem_key:
                local_row = conn.execute(
                    "SELECT * FROM content_drafts WHERE idempotency_key = ?",
                    (idem_key,),
                ).fetchone()
            if local_row is None and local_job_id is not None and post_type == "job_post":
                local_row = conn.execute(
                    "SELECT * FROM content_drafts WHERE post_type = ? AND job_id = ? ORDER BY id LIMIT 1",
                    (post_type, local_job_id),
                ).fetchone()
            if local_row is None and local_job_id is None:
                local_row = conn.execute(
                    "SELECT * FROM content_drafts WHERE post_type = ? AND headline = ? AND original_url = ? ORDER BY id LIMIT 1",
                    (post_type, headline, orig_url),
                ).fetchone()

            if local_row is not None:
                local_d = dict(local_row)
                local_updated = local_d.get("updated_at") or ""
                incoming_updated = draft.get("updated_at") or ""
                incoming_is_newer = incoming_updated > local_updated

                local_pub = local_d.get("publish_status") or "not_published"
                inc_pub = draft.get("publish_status") or "not_published"
                local_rank = PUBLISH_RANK.get(local_pub, 0)
                inc_rank = PUBLISH_RANK.get(inc_pub, 0)

                if inc_rank > local_rank:
                    merged_pub = inc_pub
                    merged_pub_at = draft.get("published_at") or local_d.get("published_at")
                    merged_urn = draft.get("linkedin_post_urn") or local_d.get("linkedin_post_urn")
                    merged_note = draft.get("manual_published_note") or local_d.get("manual_published_note") or ""
                else:
                    merged_pub = local_pub
                    merged_pub_at = local_d.get("published_at") or draft.get("published_at")
                    merged_urn = local_d.get("linkedin_post_urn") or draft.get("linkedin_post_urn")
                    merged_note = local_d.get("manual_published_note") or draft.get("manual_published_note") or ""

                local_app = local_d.get("approval_status") or "pending_review"
                inc_app = draft.get("approval_status") or "pending_review"
                if merged_pub in {"api_published", "manual_published"}:
                    if local_app == "approved" or inc_app == "approved":
                        merged_app = "approved"
                    else:
                        merged_app = local_app
                else:
                    merged_app = inc_app if incoming_is_newer else local_app

                merged_updated = incoming_updated if incoming_is_newer else local_updated

                if incoming_is_newer:
                    conn.execute(
                        """
                        UPDATE content_drafts
                        SET job_id = COALESCE(?, job_id),
                            headline = ?,
                            caption = ?,
                            hashtags = ?,
                            cta = ?,
                            source_attribution = ?,
                            graphic_brief = ?,
                            graphic_path = ?,
                            original_url = ?,
                            verification_status = ?,
                            source_name = ?,
                            ai_provider = ?,
                            ai_model = ?,
                            approval_status = ?,
                            publish_status = ?,
                            linkedin_post_urn = ?,
                            idempotency_key = COALESCE(?, idempotency_key),
                            published_at = ?,
                            manual_published_note = ?,
                            impressions = ?,
                            likes = ?,
                            comments = ?,
                            shares = ?,
                            updated_at = ?
                        WHERE id = ?
                        """,
                        (
                            local_job_id,
                            headline,
                            draft.get("caption") or local_d["caption"],
                            draft.get("hashtags") or "",
                            draft.get("cta") or "",
                            draft.get("source_attribution") or "",
                            draft.get("graphic_brief") or "",
                            graphic_path,
                            orig_url,
                            draft.get("verification_status") or local_d["verification_status"],
                            draft.get("source_name") or "",
                            draft.get("ai_provider") or "template",
                            draft.get("ai_model") or "",
                            merged_app,
                            merged_pub,
                            merged_urn,
                            idem_key,
                            merged_pub_at,
                            merged_note,
                            int(draft.get("impressions") or 0),
                            int(draft.get("likes") or 0),
                            int(draft.get("comments") or 0),
                            int(draft.get("shares") or 0),
                            merged_updated,
                            local_d["id"],
                        ),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE content_drafts
                        SET job_id = COALESCE(?, job_id),
                            approval_status = ?,
                            publish_status = ?,
                            linkedin_post_urn = ?,
                            idempotency_key = COALESCE(?, idempotency_key),
                            published_at = ?,
                            manual_published_note = ?,
                            updated_at = ?
                        WHERE id = ?
                        """,
                        (
                            local_job_id,
                            merged_app,
                            merged_pub,
                            merged_urn,
                            idem_key,
                            merged_pub_at,
                            merged_note,
                            merged_updated,
                            local_d["id"],
                        ),
                    )
            else:
                conn.execute(
                    """
                    INSERT INTO content_drafts (
                        job_id, post_type, headline, caption, hashtags, cta,
                        source_attribution, graphic_brief, graphic_path, original_url,
                        verification_status, source_name, ai_provider, ai_model,
                        approval_status, publish_status, linkedin_post_urn, idempotency_key,
                        published_at, manual_published_note, impressions, likes, comments, shares,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        local_job_id,
                        post_type,
                        headline,
                        draft.get("caption") or "",
                        draft.get("hashtags") or "",
                        draft.get("cta") or "",
                        draft.get("source_attribution") or "",
                        draft.get("graphic_brief") or "",
                        graphic_path,
                        orig_url,
                        draft.get("verification_status") or "uncertain",
                        draft.get("source_name") or "",
                        draft.get("ai_provider") or "template",
                        draft.get("ai_model") or "",
                        draft.get("approval_status") or "pending_review",
                        draft.get("publish_status") or "not_published",
                        draft.get("linkedin_post_urn"),
                        idem_key,
                        draft.get("published_at"),
                        draft.get("manual_published_note") or "",
                        int(draft.get("impressions") or 0),
                        int(draft.get("likes") or 0),
                        int(draft.get("comments") or 0),
                        int(draft.get("shares") or 0),
                        draft.get("created_at") or now,
                        draft.get("updated_at") or now,
                    ),
                )
            counts["content_drafts"] += 1

        # 4. Upsert runs
        for run in payload.get("runs") or []:
            run_id = (run.get("run_id") or "").strip()
            if not run_id:
                continue
            existing_run = conn.execute("SELECT status FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            if existing_run is None:
                conn.execute(
                    """
                    INSERT INTO runs (
                        run_id, started_at, ended_at, status, current_stage,
                        filters_json, stages_json, checkpoint_json,
                        records_discovered, records_verified, records_duplicates,
                        records_drafts_created, errors_json, summary
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        run_id,
                        run.get("started_at") or now,
                        run.get("ended_at"),
                        run.get("status") or "completed",
                        run.get("current_stage") or "done",
                        run.get("filters_json") or "{}",
                        run.get("stages_json") or "{}",
                        run.get("checkpoint_json") or "{}",
                        int(run.get("records_discovered") or 0),
                        int(run.get("records_verified") or 0),
                        int(run.get("records_duplicates") or 0),
                        int(run.get("records_drafts_created") or 0),
                        run.get("errors_json") or "[]",
                        run.get("summary") or "",
                    ),
                )
                counts["runs"] += 1
            elif existing_run["status"] in {"running", "interrupted"} and run.get("status") in {"completed", "partial"}:
                conn.execute(
                    """
                    UPDATE runs
                    SET ended_at = ?,
                        status = ?,
                        current_stage = ?,
                        stages_json = ?,
                        checkpoint_json = ?,
                        records_discovered = ?,
                        records_verified = ?,
                        records_duplicates = ?,
                        records_drafts_created = ?,
                        errors_json = ?,
                        summary = ?
                    WHERE run_id = ?
                    """,
                    (
                        run.get("ended_at") or now,
                        run.get("status"),
                        run.get("current_stage") or "done",
                        run.get("stages_json") or "{}",
                        run.get("checkpoint_json") or "{}",
                        int(run.get("records_discovered") or 0),
                        int(run.get("records_verified") or 0),
                        int(run.get("records_duplicates") or 0),
                        int(run.get("records_drafts_created") or 0),
                        run.get("errors_json") or "[]",
                        run.get("summary") or "",
                        run_id,
                    ),
                )
                counts["runs"] += 1

        # 5. Upsert non-secret app_settings
        for key, value in (payload.get("app_settings") or {}).items():
            if key in EXCLUDED_SETTINGS:
                continue
            conn.execute(
                """
                INSERT INTO app_settings(key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value_json = excluded.value_json,
                    updated_at = excluded.updated_at
                """,
                (key, json.dumps(value), now),
            )
            counts["app_settings"] += 1

    return counts


def _gist_headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {settings.state_sync_github_token.strip()}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def pull_state_from_gist() -> bool:
    """Best-effort pull of state snapshot from a configured Private GitHub Gist."""
    gist_id = (settings.state_sync_gist_id or "").strip()
    token = (settings.state_sync_github_token or "").strip()
    if not gist_id or not token:
        return False

    try:
        with httpx.Client(timeout=12) as client:
            resp = client.get(f"{GIST_API_BASE}/{gist_id}", headers=_gist_headers())
            resp.raise_for_status()
            data = resp.json()
            files = data.get("files") or {}
            file_obj = files.get(GIST_FILENAME)
            if not file_obj:
                return False
            content = file_obj.get("content") or ""
            if file_obj.get("truncated") and file_obj.get("raw_url"):
                raw_resp = client.get(file_obj["raw_url"], headers=_gist_headers())
                raw_resp.raise_for_status()
                content = raw_resp.text
            if not content.strip():
                return False
            payload = json.loads(content)
            if isinstance(payload, dict):
                import_state_dict(payload)
                return True
    except Exception as exc:
        logger.warning("Best-effort Gist state pull failed: %s", exc)
    return False


def push_state_to_gist() -> bool:
    """Best-effort push of current state snapshot to a configured Private GitHub Gist."""
    gist_id = (settings.state_sync_gist_id or "").strip()
    token = (settings.state_sync_github_token or "").strip()
    if not gist_id or not token:
        return False

    try:
        payload = export_state_dict()
        body = {
            "files": {
                GIST_FILENAME: {
                    "content": json.dumps(payload, indent=2),
                }
            }
        }
        with httpx.Client(timeout=15) as client:
            resp = client.patch(f"{GIST_API_BASE}/{gist_id}", headers=_gist_headers(), json=body)
            resp.raise_for_status()
        return True
    except Exception as exc:
        logger.warning("Best-effort Gist state push failed: %s", exc)
    return False
