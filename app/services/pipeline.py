"""Checkpointed, crash-safe, resumable Daily Job Hunt pipeline.

Every run has:
- Unique run_id
- Persisted stage status (discover -> verify_dedup -> generate_drafts -> done)
- Checkpointed progress (completed_source_ids, candidates, processed_dedup_keys, eligible_job_ids)
- Per-item SQLite transactions so crashes/interruptions never corrupt state or duplicate jobs/drafts
- Cooperative shutdown via _shutdown_event
"""

from __future__ import annotations

import json
import threading
import uuid
from typing import Any, Callable

from app.database import get_conn, utc_now_iso
from app.services.content import generate_job_draft
from app.services.discovery import RawJob, fetch_source_jobs, infer_category, matches_filters
from app.services.verification import (
    build_dedup_key,
    check_application_link,
    classify_verification,
    is_publish_eligible,
    normalize_url,
)

_run_lock = threading.Lock()
_thread_guard = threading.Lock()
_active_thread: threading.Thread | None = None
_shutdown_event = threading.Event()


class ActiveRunConflictError(RuntimeError):
    """Raised when attempting to start/resume a run while another run is active."""


class _PipelineInterrupted(RuntimeError):
    """Internal control-flow exception raised on cooperative shutdown."""


def reset_shutdown_event() -> None:
    _shutdown_event.clear()


def shutdown_pipeline(timeout: float = 5.0) -> None:
    """Signal any running pipeline worker to checkpoint and exit cleanly."""
    global _active_thread
    _shutdown_event.set()
    with _thread_guard:
        t = _active_thread
    if t is not None and t.is_alive() and t is not threading.current_thread():
        t.join(timeout=timeout)
    with _thread_guard:
        if _active_thread is not None and not _active_thread.is_alive():
            _active_thread = None
            _shutdown_event.clear()
        elif _active_thread is None:
            _shutdown_event.clear()


def _check_shutdown() -> None:
    if _shutdown_event.is_set():
        raise _PipelineInterrupted("Pipeline interrupted by shutdown signal.")


def _update_run(run_id: str, **fields: Any) -> None:
    if not fields:
        return
    cols = ", ".join(f"{k} = ?" for k in fields)
    vals = list(fields.values()) + [run_id]
    with get_conn() as conn:
        conn.execute(f"UPDATE runs SET {cols} WHERE run_id = ?", vals)


def _serialize_candidate(rj: RawJob, category: str) -> dict[str, Any]:
    return {
        "employer_name": rj.employer_name,
        "title": rj.title,
        "original_url": rj.original_url,
        "source_name": rj.source_name,
        "source_type": rj.source_type,
        "source_job_id": rj.source_job_id,
        "description": rj.description,
        "location": rj.location,
        "work_arrangement": rj.work_arrangement,
        "experience_requirement": rj.experience_requirement,
        "employment_type": rj.employment_type,
        "salary": rj.salary,
        "eligibility_criteria": rj.eligibility_criteria,
        "application_deadline": rj.application_deadline,
        "category": category,
    }


def _deserialize_candidate(cand: dict[str, Any]) -> tuple[RawJob, str]:
    rj = RawJob(
        employer_name=cand.get("employer_name") or "",
        title=cand.get("title") or "",
        original_url=cand.get("original_url") or "",
        source_name=cand.get("source_name") or "",
        source_type=cand.get("source_type") or "sample",
        source_job_id=cand.get("source_job_id") or "",
        description=cand.get("description") or "",
        location=cand.get("location") or "India",
        work_arrangement=cand.get("work_arrangement") or "Unspecified",
        experience_requirement=cand.get("experience_requirement") or "Unspecified",
        employment_type=cand.get("employment_type") or "Unspecified",
        salary=cand.get("salary"),
        eligibility_criteria=cand.get("eligibility_criteria"),
        application_deadline=cand.get("application_deadline"),
    )
    cat = cand.get("category") or infer_category(rj.title, rj.description)
    return rj, cat


def _default_stages() -> dict[str, str]:
    return {
        "discover": "pending",
        "verify_dedup": "pending",
        "generate_drafts": "pending",
    }


def _default_checkpoint() -> dict[str, Any]:
    return {
        "completed_source_ids": [],
        "candidates": [],
        "processed_dedup_keys": [],
        "eligible_job_ids": [],
    }


def _load_json_dict(raw: str | None, fallback: dict[str, Any]) -> dict[str, Any]:
    if not raw:
        return dict(fallback)
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            merged = dict(fallback)
            merged.update(parsed)
            return merged
    except Exception:
        pass
    return dict(fallback)


def run_daily_pipeline(
    categories: list[str] | None = None,
    locations: list[str] | None = None,
    experience: str = "0-2 years",
    include_sample: bool = True,
    verify_links: bool = False,
    generate_drafts: bool = True,
    max_drafts: int = 5,
    existing_run_id: str | None = None,
    resume: bool = False,
) -> dict[str, Any]:
    """Execute or resume the checkpointed daily discovery, verification, and draft pipeline."""
    run_id = existing_run_id or f"run-{uuid.uuid4().hex[:10]}"
    now = utc_now_iso()
    filters = {
        "categories": categories or [],
        "locations": locations or [],
        "experience": experience,
        "include_sample": include_sample,
        "verify_links": verify_links,
        "generate_drafts": generate_drafts,
        "max_drafts": max_drafts,
    }

    stages = _default_stages()
    checkpoint = _default_checkpoint()
    errors: list[str] = []
    discovered_count = 0
    verified_count = 0
    duplicates_count = 0
    drafts_created = 0

    with _run_lock:
        with get_conn() as conn:
            active_row = conn.execute(
                "SELECT run_id FROM runs WHERE status = 'running' LIMIT 1"
            ).fetchone()
            if active_row and active_row["run_id"] != existing_run_id:
                raise ActiveRunConflictError(
                    f"Another pipeline run ({active_row['run_id']}) is currently active."
                )

            existing_row = None
            if existing_run_id:
                existing_row = conn.execute(
                    "SELECT * FROM runs WHERE run_id = ?",
                    (existing_run_id,),
                ).fetchone()

            if existing_row is not None:
                stages = _load_json_dict(existing_row["stages_json"], _default_stages())
                checkpoint = _load_json_dict(existing_row["checkpoint_json"], _default_checkpoint())
                try:
                    errors = json.loads(existing_row["errors_json"] or "[]")
                    if not isinstance(errors, list):
                        errors = []
                except Exception:
                    errors = []
                discovered_count = int(existing_row["records_discovered"] or 0)
                verified_count = int(existing_row["records_verified"] or 0)
                duplicates_count = int(existing_row["records_duplicates"] or 0)
                drafts_created = int(existing_row["records_drafts_created"] or 0)

                if resume:
                    # Strip prior fatal crash markers so a clean resumed run can finish as 'completed'
                    errors = [e for e in errors if not str(e).startswith("Pipeline error:")]
                else:
                    # Retry mode: check if there are incomplete stages or failed sources.
                    enabled_sources = [
                        dict(r)
                        for r in conn.execute("SELECT id, source_type FROM job_sources WHERE enabled = 1").fetchall()
                    ]
                    if not include_sample:
                        enabled_sources = [s for s in enabled_sources if s["source_type"] != "sample"]
                    completed_src_ids = set(checkpoint.get("completed_source_ids") or [])
                    missing_sources = any(s["id"] not in completed_src_ids for s in enabled_sources)

                    if missing_sources:
                        stages["discover"] = "pending"
                        stages["verify_dedup"] = "pending"
                        if generate_drafts and max_drafts > 0:
                            stages["generate_drafts"] = "pending"
                        errors = []
                    elif all(v in {"completed", "skipped"} for v in stages.values()):
                        # Full clean idempotent retry of a completed run
                        stages = _default_stages()
                        checkpoint = _default_checkpoint()
                        errors = []
                        discovered_count = 0
                        verified_count = 0
                        duplicates_count = 0
                        drafts_created = 0
                    else:
                        errors = []

                conn.execute(
                    """
                    UPDATE runs
                    SET status = 'running',
                        ended_at = NULL,
                        filters_json = ?,
                        stages_json = ?,
                        checkpoint_json = ?,
                        records_discovered = ?,
                        records_verified = ?,
                        records_duplicates = ?,
                        records_drafts_created = ?,
                        errors_json = ?
                    WHERE run_id = ?
                    """,
                    (
                        json.dumps(filters),
                        json.dumps(stages),
                        json.dumps(checkpoint),
                        discovered_count,
                        verified_count,
                        duplicates_count,
                        drafts_created,
                        json.dumps(errors),
                        run_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO runs(
                        run_id, started_at, status, current_stage,
                        filters_json, stages_json, checkpoint_json, errors_json
                    ) VALUES (?, ?, 'running', 'discover', ?, ?, ?, '[]')
                    """,
                    (
                        run_id,
                        now,
                        json.dumps(filters),
                        json.dumps(stages),
                        json.dumps(checkpoint),
                    ),
                )

    current_stage = "discover"
    try:
        # ---------- Stage 1: Discovery ----------
        if stages.get("discover") != "completed":
            current_stage = "discover"
            stages["discover"] = "in_progress"
            _update_run(run_id, current_stage="discover", stages_json=json.dumps(stages))
            _check_shutdown()

            with get_conn() as conn:
                sources = [
                    dict(r)
                    for r in conn.execute("SELECT * FROM job_sources WHERE enabled = 1 ORDER BY id").fetchall()
                ]
            if not include_sample:
                sources = [s for s in sources if s["source_type"] != "sample"]

            completed_src_ids = set(int(x) for x in (checkpoint.get("completed_source_ids") or []))
            candidates: list[dict[str, Any]] = list(checkpoint.get("candidates") or [])
            seen_cand_keys = {
                (c.get("original_url", ""), c.get("source_job_id", ""), c.get("title", ""))
                for c in candidates
            }

            for src in sources:
                _check_shutdown()
                if int(src["id"]) in completed_src_ids:
                    continue

                fetched, err = fetch_source_jobs(src)
                with get_conn() as conn:
                    conn.execute(
                        "UPDATE job_sources SET last_fetched_at = ?, last_status = ? WHERE id = ?",
                        (utc_now_iso(), "ok" if not err else f"error: {err[:120]}", src["id"]),
                    )

                if err:
                    errors.append(err)
                    _update_run(
                        run_id,
                        errors_json=json.dumps(errors),
                        checkpoint_json=json.dumps(checkpoint),
                    )
                    _check_shutdown()
                    continue

                for rj in fetched:
                    cat = infer_category(rj.title, rj.description)
                    if matches_filters(rj, cat, categories or [], locations or [], experience):
                        cand_key = (rj.original_url, rj.source_job_id, rj.title)
                        if cand_key not in seen_cand_keys:
                            seen_cand_keys.add(cand_key)
                            candidates.append(_serialize_candidate(rj, cat))

                completed_src_ids.add(int(src["id"]))
                checkpoint["completed_source_ids"] = sorted(completed_src_ids)
                checkpoint["candidates"] = candidates
                discovered_count = len(candidates)

                _update_run(
                    run_id,
                    checkpoint_json=json.dumps(checkpoint),
                    records_discovered=discovered_count,
                    errors_json=json.dumps(errors),
                )
                _check_shutdown()

            discovered_count = len(candidates)
            stages["discover"] = "completed"
            _update_run(
                run_id,
                stages_json=json.dumps(stages),
                checkpoint_json=json.dumps(checkpoint),
                records_discovered=discovered_count,
                errors_json=json.dumps(errors),
            )
        else:
            candidates = list(checkpoint.get("candidates") or [])
            discovered_count = len(candidates)

        # ---------- Stage 2: Verify & Deduplicate ----------
        if stages.get("verify_dedup") != "completed":
            current_stage = "verify_dedup"
            stages["verify_dedup"] = "in_progress"
            _update_run(run_id, current_stage="verify_dedup", stages_json=json.dumps(stages))
            _check_shutdown()

            processed_keys = set(checkpoint.get("processed_dedup_keys") or [])
            publish_eligible_job_ids: list[int] = list(checkpoint.get("eligible_job_ids") or [])

            for cand in candidates:
                _check_shutdown()
                rj, cat = _deserialize_candidate(cand)
                norm_url = normalize_url(rj.original_url)
                dedup_key = build_dedup_key(rj.employer_name, rj.title, rj.location, rj.source_job_id)

                if dedup_key in processed_keys:
                    continue

                link_status = "unchecked"
                link_note = ""
                if verify_links:
                    link_status, link_note = check_application_link(rj.original_url)

                vstatus, lstatus, vnotes = classify_verification(
                    source_type=rj.source_type,
                    original_url=rj.original_url,
                    employer_name=rj.employer_name,
                    title=rj.title,
                    description=rj.description,
                    link_status=link_status,
                )
                if link_note:
                    vnotes = f"{vnotes} {link_note}".strip()

                check_time = utc_now_iso()
                with get_conn() as conn:
                    existing = conn.execute(
                        "SELECT id, verification_status FROM jobs WHERE normalized_url = ? OR dedup_key = ? ORDER BY id LIMIT 1",
                        (norm_url, dedup_key),
                    ).fetchone()
                    if existing:
                        duplicates_count += 1
                        conn.execute(
                            """
                            UPDATE jobs
                            SET last_checked_at = ?,
                                link_status = ?,
                                verification_status = ?,
                                verification_notes = ?,
                                listing_status = ?
                            WHERE id = ?
                            """,
                            (check_time, link_status, vstatus, vnotes, lstatus, existing["id"]),
                        )
                        job_id = int(existing["id"])
                    else:
                        cur = conn.execute(
                            """
                            INSERT INTO jobs (
                                employer_name, title, description, category, location, work_arrangement,
                                experience_requirement, employment_type, salary, eligibility_criteria,
                                application_deadline, original_url, normalized_url, source_name,
                                source_type, source_job_id, dedup_key, is_duplicate,
                                verification_status, verification_notes, link_status, listing_status,
                                discovered_at, last_checked_at, run_id
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                rj.employer_name,
                                rj.title,
                                rj.description,
                                cat,
                                rj.location,
                                rj.work_arrangement,
                                rj.experience_requirement,
                                rj.employment_type,
                                rj.salary,
                                rj.eligibility_criteria,
                                rj.application_deadline,
                                rj.original_url,
                                norm_url,
                                rj.source_name,
                                rj.source_type,
                                rj.source_job_id,
                                dedup_key,
                                vstatus,
                                vnotes,
                                link_status,
                                lstatus,
                                check_time,
                                check_time,
                                run_id,
                            ),
                        )
                        job_id = int(cur.lastrowid)

                    if is_publish_eligible(vstatus, lstatus):
                        verified_count += 1
                        if job_id not in publish_eligible_job_ids:
                            publish_eligible_job_ids.append(job_id)

                    processed_keys.add(dedup_key)
                    checkpoint["processed_dedup_keys"] = list(processed_keys)
                    checkpoint["eligible_job_ids"] = publish_eligible_job_ids

                    conn.execute(
                        """
                        UPDATE runs
                        SET checkpoint_json = ?,
                            records_verified = ?,
                            records_duplicates = ?
                        WHERE run_id = ?
                        """,
                        (json.dumps(checkpoint), verified_count, duplicates_count, run_id),
                    )
                _check_shutdown()

            stages["verify_dedup"] = "completed"
            _update_run(
                run_id,
                stages_json=json.dumps(stages),
                checkpoint_json=json.dumps(checkpoint),
                records_verified=verified_count,
                records_duplicates=duplicates_count,
            )
        else:
            publish_eligible_job_ids = list(checkpoint.get("eligible_job_ids") or [])

        # ---------- Stage 3: Draft Content Generation ----------
        if generate_drafts and max_drafts > 0:
            if stages.get("generate_drafts") != "completed":
                current_stage = "generate_drafts"
                stages["generate_drafts"] = "in_progress"
                _update_run(run_id, current_stage="generate_drafts", stages_json=json.dumps(stages))
                _check_shutdown()

                for job_id in publish_eligible_job_ids[:max_drafts]:
                    _check_shutdown()
                    idem_key = f"job-post-{job_id}"
                    with get_conn() as conn:
                        already = conn.execute(
                            "SELECT id FROM content_drafts WHERE idempotency_key = ?",
                            (idem_key,),
                        ).fetchone()
                        if already:
                            continue
                        job_row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
                        if not job_row:
                            continue
                        job_dict = dict(job_row)

                    if not is_publish_eligible(
                        job_dict.get("verification_status", "uncertain"),
                        job_dict.get("listing_status", "uncertain"),
                    ):
                        continue

                    draft = generate_job_draft(job_dict, idempotency_key=idem_key)
                    if draft.get("warning"):
                        errors.append(draft["warning"])
                    now_ts = utc_now_iso()

                    with get_conn() as conn:
                        cur = conn.execute(
                            """
                            INSERT OR IGNORE INTO content_drafts (
                                job_id, post_type, headline, caption, hashtags, cta,
                                source_attribution, graphic_brief, graphic_path, original_url,
                                verification_status, source_name, ai_provider, ai_model,
                                approval_status, publish_status, idempotency_key, created_at, updated_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending_review', 'not_published', ?, ?, ?)
                            """,
                            (
                                draft["job_id"],
                                draft["post_type"],
                                draft["headline"],
                                draft["caption"],
                                draft["hashtags"],
                                draft["cta"],
                                draft["source_attribution"],
                                draft["graphic_brief"],
                                draft["graphic_path"],
                                draft["original_url"],
                                draft["verification_status"],
                                draft["source_name"],
                                draft["ai_provider"],
                                draft["ai_model"],
                                draft["idempotency_key"],
                                now_ts,
                                now_ts,
                            ),
                        )
                        if cur.rowcount and cur.rowcount > 0:
                            drafts_created += 1
                        conn.execute(
                            """
                            UPDATE runs
                            SET records_drafts_created = ?,
                                errors_json = ?
                            WHERE run_id = ?
                            """,
                            (drafts_created, json.dumps(errors), run_id),
                        )
                    _check_shutdown()

                stages["generate_drafts"] = "completed"
        else:
            stages["generate_drafts"] = "skipped"

        final_status = "partial" if errors else "completed"
        summary = (
            f"Discovered {discovered_count} job(s), verified {verified_count}, "
            f"skipped/updated {duplicates_count} duplicate(s), created {drafts_created} new draft(s)."
        )
        _update_run(
            run_id,
            ended_at=utc_now_iso(),
            status=final_status,
            current_stage="done",
            stages_json=json.dumps(stages),
            checkpoint_json=json.dumps(checkpoint),
            records_discovered=discovered_count,
            records_verified=verified_count,
            records_duplicates=duplicates_count,
            records_drafts_created=drafts_created,
            errors_json=json.dumps(errors),
            summary=summary,
        )
    except _PipelineInterrupted:
        _update_run(
            run_id,
            ended_at=utc_now_iso(),
            status="interrupted",
            current_stage=current_stage,
            stages_json=json.dumps(stages),
            checkpoint_json=json.dumps(checkpoint),
            records_discovered=discovered_count,
            records_verified=verified_count,
            records_duplicates=duplicates_count,
            records_drafts_created=drafts_created,
            errors_json=json.dumps(errors),
            summary=f"Run interrupted during '{current_stage}'. Progress checkpointed safely for resume.",
        )
    except Exception as exc:  # pragma: no cover - defensive checkpointing
        errors.append(f"Pipeline error: {exc}")
        _update_run(
            run_id,
            ended_at=utc_now_iso(),
            status="failed",
            current_stage=current_stage,
            stages_json=json.dumps(stages),
            checkpoint_json=json.dumps(checkpoint),
            records_discovered=discovered_count,
            records_verified=verified_count,
            records_duplicates=duplicates_count,
            records_drafts_created=drafts_created,
            errors_json=json.dumps(errors),
            summary=f"Run stopped with error: {exc}",
        )

    with get_conn() as conn:
        row = conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        return dict(row) if row else {"run_id": run_id, "status": "failed"}


def start_background_run(
    categories: list[str] | None = None,
    locations: list[str] | None = None,
    experience: str = "0-2 years",
    include_sample: bool = True,
    verify_links: bool = False,
    generate_drafts: bool = True,
    max_drafts: int = 5,
    on_complete: Callable[[], Any] | None = None,
) -> tuple[bool, dict[str, Any]]:
    """Start a non-blocking background run or return the active run if already running."""
    global _active_thread
    now = utc_now_iso()
    run_id = f"run-{uuid.uuid4().hex[:10]}"
    filters = {
        "categories": categories or [],
        "locations": locations or [],
        "experience": experience,
        "include_sample": include_sample,
        "verify_links": verify_links,
        "generate_drafts": generate_drafts,
        "max_drafts": max_drafts,
    }
    stages = _default_stages()
    checkpoint = _default_checkpoint()

    with _run_lock:
        with get_conn() as conn:
            active_row = conn.execute(
                "SELECT * FROM runs WHERE status = 'running' ORDER BY started_at DESC LIMIT 1"
            ).fetchone()
            if active_row is not None:
                return True, dict(active_row)

            conn.execute(
                """
                INSERT INTO runs(
                    run_id, started_at, status, current_stage,
                    filters_json, stages_json, checkpoint_json, errors_json
                ) VALUES (?, ?, 'running', 'discover', ?, ?, ?, '[]')
                """,
                (
                    run_id,
                    now,
                    json.dumps(filters),
                    json.dumps(stages),
                    json.dumps(checkpoint),
                ),
            )
            initial_row = conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()

        def _worker() -> None:
            global _active_thread
            try:
                res = run_daily_pipeline(
                    categories=categories,
                    locations=locations,
                    experience=experience,
                    include_sample=include_sample,
                    verify_links=verify_links,
                    generate_drafts=generate_drafts,
                    max_drafts=max_drafts,
                    existing_run_id=run_id,
                    resume=False,
                )
                if on_complete and res.get("status") in {"completed", "partial"}:
                    try:
                        on_complete()
                    except Exception:
                        pass
            finally:
                with _thread_guard:
                    if _active_thread is threading.current_thread():
                        _active_thread = None

        t = threading.Thread(target=_worker, name=f"hb-{run_id}", daemon=True)
        with _thread_guard:
            _active_thread = t
        t.start()
        return False, dict(initial_row)


def resume_background_run(
    run_id: str,
    on_complete: Callable[[], Any] | None = None,
) -> dict[str, Any]:
    """Resume an interrupted, failed, or partial run asynchronously."""
    global _active_thread
    with _run_lock:
        with get_conn() as conn:
            row = conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            if not row:
                raise KeyError("Run not found.")
            active_row = conn.execute(
                "SELECT run_id FROM runs WHERE status = 'running' LIMIT 1"
            ).fetchone()
            if active_row is not None:
                raise ActiveRunConflictError(
                    f"Another pipeline run ({active_row['run_id']}) is currently active."
                )
            if row["status"] == "completed":
                raise ValueError("Run is already completed.")

            filters = json.loads(row["filters_json"] or "{}")
            conn.execute(
                "UPDATE runs SET status = 'running', ended_at = NULL WHERE run_id = ?",
                (run_id,),
            )
            updated_row = conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()

        def _worker() -> None:
            global _active_thread
            try:
                res = run_daily_pipeline(
                    categories=filters.get("categories", []),
                    locations=filters.get("locations", []),
                    experience=filters.get("experience", "0-2 years"),
                    include_sample=filters.get("include_sample", True),
                    verify_links=filters.get("verify_links", False),
                    generate_drafts=filters.get("generate_drafts", True),
                    max_drafts=filters.get("max_drafts", 5),
                    existing_run_id=run_id,
                    resume=True,
                )
                if on_complete and res.get("status") in {"completed", "partial"}:
                    try:
                        on_complete()
                    except Exception:
                        pass
            finally:
                with _thread_guard:
                    if _active_thread is threading.current_thread():
                        _active_thread = None

        t = threading.Thread(target=_worker, name=f"hb-resume-{run_id}", daemon=True)
        with _thread_guard:
            _active_thread = t
        t.start()
        return dict(updated_row)
