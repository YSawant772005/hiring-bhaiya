"""Hiring Bhaiya Job Engine — FastAPI Backend & Dashboard."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import re
import socket
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from app.config import ALL_LOCATIONS, DEFAULT_CATEGORIES, DEFAULT_LOCATIONS, mask_secret, settings
from app.database import (
    get_conn,
    get_setting,
    init_db,
    recover_interrupted_runs,
    set_setting,
    utc_now_iso,
)
from app.schemas import (
    AuthVerifyRequest,
    DraftUpdateRequest,
    GenerateDraftRequest,
    JobSourceCreate,
    JobSourceToggle,
    ManualPublishRequest,
    RunRequest,
    SettingsUpdateRequest,
    StateImportPayload,
)
from app.services.ai_providers import get_effective_key, get_provider_health
from app.services.content import (
    ensure_draft_graphic,
    generate_job_draft,
    generate_roundup_draft,
    get_generated_dir,
)
from app.services.linkedin import (
    build_oauth_authorize_url,
    exchange_code_for_token,
    get_linkedin_status,
    publish_approved_draft_via_api,
    verify_oauth_state,
)
from app.services.pipeline import (
    ActiveRunConflictError,
    reset_shutdown_event,
    resume_background_run,
    run_daily_pipeline,
    shutdown_pipeline,
    start_background_run,
)
from app.services.state_sync import (
    export_state_dict,
    import_state_dict,
    pull_state_from_gist,
    push_state_to_gist,
)
from app.services.verification import is_publish_eligible

COOKIE_NAME = "hb_session"
SESSION_MAX_AGE_SECONDS = 30 * 24 * 3600
_SAFE_PNG_NAME_RE = re.compile(r"^[a-z0-9._-]+\.png$")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    reset_shutdown_event()
    init_db()
    recover_interrupted_runs()
    get_generated_dir()
    pull_state_from_gist()
    recover_interrupted_runs()
    try:
        yield
    finally:
        shutdown_pipeline(timeout=5.0)


app = FastAPI(
    title="Hiring Bhaiya Job Engine",
    description="Free-first, approval-gated job discovery and LinkedIn content management system.",
    version="1.0.0",
    lifespan=lifespan,
)

STATIC_DIR = Path(__file__).parent / "static"
TEMPLATES_DIR = Path(__file__).parent / "templates"

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))


# ---------------- Auth Helpers & Dependencies ----------------

def _is_passcode_required() -> bool:
    return bool((settings.dashboard_passcode or "").strip())


def _sign_session_cookie(issued_at: int | None = None) -> str:
    ts = issued_at if issued_at is not None else int(time.time())
    payload = f"hb1.{ts}.{settings.dashboard_passcode}"
    sig = hmac.new(
        (settings.secret_key or "local-dev-change-me").encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"hb1.{ts}.{sig}"


def _verify_session_cookie(cookie_val: str | None) -> bool:
    if not cookie_val:
        return False
    parts = cookie_val.split(".")
    if len(parts) != 3 or parts[0] != "hb1":
        return False
    try:
        ts = int(parts[1])
    except ValueError:
        return False
    now = int(time.time())
    if ts > now + 60 or (now - ts) > SESSION_MAX_AGE_SECONDS:
        return False
    expected = _sign_session_cookie(issued_at=ts)
    return hmac.compare_digest(cookie_val, expected)


def _has_valid_passcode_auth(request: Request) -> bool:
    if not _is_passcode_required():
        return True
    expected = settings.dashboard_passcode
    header_code = request.headers.get("X-Dashboard-Passcode")
    if header_code is not None and hmac.compare_digest(header_code, expected):
        return True
    if _verify_session_cookie(request.cookies.get(COOKIE_NAME)):
        return True
    return False


def _has_valid_automation_token(request: Request) -> bool:
    expected = (settings.automation_api_token or "").strip()
    if not expected:
        return False
    x_tok = request.headers.get("X-Automation-Token")
    if x_tok is not None and hmac.compare_digest(x_tok.strip(), expected):
        return True
    auth = request.headers.get("Authorization") or ""
    if auth.lower().startswith("bearer "):
        bearer = auth[7:].strip()
        if bearer and hmac.compare_digest(bearer, expected):
            return True
    return False


def require_dashboard_auth(request: Request) -> None:
    if _has_valid_passcode_auth(request):
        return
    raise HTTPException(status_code=401, detail="Dashboard authentication required.")


def require_automation_or_dashboard_auth(request: Request) -> None:
    if _has_valid_passcode_auth(request) or _has_valid_automation_token(request):
        return
    raise HTTPException(status_code=401, detail="Authentication required (dashboard passcode or automation token).")


# ---------------- SSRF Validation Helper ----------------

def _is_disallowed_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return bool(
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_reserved
        or ip_obj.is_multicast
        or ip_obj.is_unspecified
    )


def _validate_rss_url(raw_url: str) -> str:
    url = (raw_url or "").strip()
    parsed = urlparse(url)
    if parsed.scheme.lower() != "https":
        raise HTTPException(status_code=400, detail="RSS source URL must use https://.")
    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise HTTPException(status_code=400, detail="RSS source URL must include a valid hostname.")
    if hostname in {"localhost", "ip6-localhost", "ip6-loopback"} or hostname.endswith((".localhost", ".local", ".internal")):
        raise HTTPException(status_code=400, detail="SSRF safeguard: local or internal hostnames are not allowed.")

    # Reject IP literals (including decimal/hex/octal IPv4 forms) in private/non-public ranges
    try:
        ip_literal = ipaddress.ip_address(hostname)
    except ValueError:
        ip_literal = None

    if ip_literal is not None:
        if _is_disallowed_ip(ip_literal):
            raise HTTPException(status_code=400, detail="SSRF safeguard: private or non-public IP addresses are not allowed.")
        return url

    try:
        packed_v4 = socket.inet_aton(hostname)
    except OSError:
        packed_v4 = None

    if packed_v4 is not None:
        v4_obj = ipaddress.IPv4Address(packed_v4)
        if _is_disallowed_ip(v4_obj) or str(v4_obj) != hostname:
            raise HTTPException(
                status_code=400,
                detail="SSRF safeguard: non-canonical or non-public IPv4 hostnames are not allowed.",
            )

    if re.fullmatch(r"(?:\d+|0x[0-9a-f]+)(?:\.(?:\d+|0x[0-9a-f]+)){0,3}", hostname):
        raise HTTPException(
            status_code=400,
            detail="SSRF safeguard: numeric or hex IP hostnames are not allowed.",
        )

    # Best-effort DNS resolution check when online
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
                    raise HTTPException(
                        status_code=400,
                        detail="SSRF safeguard: RSS hostname resolves to a private or non-public IP address.",
                    )
            except ValueError:
                continue
    except socket.gaierror:
        # Allow syntactically valid public HTTPS hostnames when DNS is offline
        pass

    return url


# ---------------- Dashboard, Health, Auth & Lazy Graphics ----------------

@app.get("/", response_class=HTMLResponse)
async def dashboard(request: Request):
    return templates.TemplateResponse(request, "index.html", {"app_name": "Hiring Bhaiya Job Engine"})


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"ok": True, "service": "hiring-bhaiya-job-engine", "env": settings.app_env}


@app.get("/api/auth/status")
def auth_status(request: Request) -> dict[str, Any]:
    required = _is_passcode_required()
    return {
        "passcode_required": required,
        "authenticated": _has_valid_passcode_auth(request) if required else True,
    }


@app.post("/api/auth/verify")
def auth_verify(req: AuthVerifyRequest):
    if not _is_passcode_required():
        return {"ok": True, "passcode_required": False, "authenticated": True}
    if not req.passcode or not hmac.compare_digest(req.passcode, settings.dashboard_passcode):
        raise HTTPException(status_code=401, detail="Invalid dashboard passcode.")

    resp = JSONResponse({"ok": True, "passcode_required": True, "authenticated": True})
    resp.set_cookie(
        key=COOKIE_NAME,
        value=_sign_session_cookie(),
        httponly=True,
        samesite="lax",
        secure=(settings.app_env == "production"),
        max_age=SESSION_MAX_AGE_SECONDS,
        path="/",
    )
    return resp


@app.post("/api/auth/logout")
def auth_logout():
    resp = JSONResponse({"ok": True})
    resp.delete_cookie(key=COOKIE_NAME, path="/")
    return resp


@app.get("/generated/{filename}", dependencies=[Depends(require_dashboard_auth)])
def serve_generated_graphic(filename: str):
    if Path(filename).name != filename or not _SAFE_PNG_NAME_RE.match(filename):
        raise HTTPException(status_code=400, detail="Invalid graphic filename.")

    gen_dir = get_generated_dir()
    file_path = gen_dir / filename
    if not file_path.exists():
        with get_conn() as conn:
            row = conn.execute(
                "SELECT * FROM content_drafts WHERE graphic_path = ? ORDER BY id DESC LIMIT 1",
                (f"/generated/{filename}",),
            ).fetchone()
        if row:
            regenerated = ensure_draft_graphic(dict(row))
            if regenerated is not None:
                file_path = regenerated

    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Generated graphic not found.")

    return FileResponse(file_path, media_type="image/png")


# ---------------- Daily Run & Run History ----------------

def _format_run(row: dict[str, Any]) -> dict[str, Any]:
    return {
        **row,
        "filters": json.loads(row.get("filters_json") or "{}"),
        "stages": json.loads(row.get("stages_json") or "{}"),
        "checkpoint": json.loads(row.get("checkpoint_json") or "{}"),
        "errors": json.loads(row.get("errors_json") or "[]"),
    }


@app.post("/api/runs", dependencies=[Depends(require_automation_or_dashboard_auth)])
def trigger_daily_run(req: RunRequest) -> dict[str, Any]:
    try:
        run = run_daily_pipeline(
            categories=req.categories,
            locations=req.locations,
            experience=req.experience,
            include_sample=req.include_sample,
            verify_links=req.verify_links,
            generate_drafts=req.generate_drafts,
            max_drafts=req.max_drafts,
        )
    except ActiveRunConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    if run.get("status") in {"completed", "partial"}:
        push_state_to_gist()
    return _format_run(run)


@app.post("/api/runs/start", dependencies=[Depends(require_automation_or_dashboard_auth)])
def start_daily_run(req: RunRequest):
    already_running, run_row = start_background_run(
        categories=req.categories,
        locations=req.locations,
        experience=req.experience,
        include_sample=req.include_sample,
        verify_links=req.verify_links,
        generate_drafts=req.generate_drafts,
        max_drafts=req.max_drafts,
        on_complete=push_state_to_gist,
    )
    status_code = 200 if already_running else 202
    return JSONResponse(
        status_code=status_code,
        content={"already_running": already_running, "run": _format_run(run_row)},
    )


@app.get("/api/runs/active", dependencies=[Depends(require_automation_or_dashboard_auth)])
def get_active_runs() -> dict[str, Any]:
    with get_conn() as conn:
        active = conn.execute(
            "SELECT * FROM runs WHERE status = 'running' ORDER BY started_at DESC LIMIT 1"
        ).fetchone()
        interrupted = conn.execute(
            "SELECT * FROM runs WHERE status = 'interrupted' ORDER BY started_at DESC LIMIT 1"
        ).fetchone()
    return {
        "active": _format_run(dict(active)) if active else None,
        "latest_interrupted": _format_run(dict(interrupted)) if interrupted else None,
    }


@app.get("/api/runs/{run_id}", dependencies=[Depends(require_automation_or_dashboard_auth)])
def get_run(run_id: str) -> dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Run not found.")
    return _format_run(dict(row))


@app.post("/api/runs/{run_id}/resume", dependencies=[Depends(require_automation_or_dashboard_auth)])
def resume_run(run_id: str):
    try:
        run_row = resume_background_run(run_id, on_complete=push_state_to_gist)
    except KeyError:
        raise HTTPException(status_code=404, detail="Run not found.")
    except ActiveRunConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    return JSONResponse(status_code=202, content={"ok": True, "run": _format_run(run_row)})


@app.post("/api/runs/{run_id}/retry", dependencies=[Depends(require_automation_or_dashboard_auth)])
def retry_run(run_id: str) -> dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Run not found.")
        if row["status"] == "running":
            raise HTTPException(status_code=409, detail="Run is currently active and cannot be retried concurrently.")
        filters = json.loads(row["filters_json"] or "{}")

    try:
        updated = run_daily_pipeline(
            categories=filters.get("categories", []),
            locations=filters.get("locations", []),
            experience=filters.get("experience", "0-2 years"),
            include_sample=filters.get("include_sample", True),
            verify_links=filters.get("verify_links", False),
            generate_drafts=filters.get("generate_drafts", True),
            max_drafts=filters.get("max_drafts", 5),
            existing_run_id=run_id,
            resume=False,
        )
    except ActiveRunConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    if updated.get("status") in {"completed", "partial"}:
        push_state_to_gist()
    return _format_run(updated)


@app.get("/api/runs", dependencies=[Depends(require_automation_or_dashboard_auth)])
def list_runs(limit: int = Query(default=25, ge=1, le=100)) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM runs ORDER BY started_at DESC LIMIT ?", (limit,)).fetchall()
    return [_format_run(dict(r)) for r in rows]


# ---------------- State Sync Endpoints ----------------

@app.get("/api/state/export", dependencies=[Depends(require_automation_or_dashboard_auth)])
def state_export() -> dict[str, Any]:
    return export_state_dict()


@app.post("/api/state/import", dependencies=[Depends(require_automation_or_dashboard_auth)])
def state_import(payload: StateImportPayload) -> dict[str, Any]:
    counts = import_state_dict(payload.model_dump())
    return {"ok": True, "imported": counts}


# ---------------- Job Library ----------------

@app.get("/api/jobs", dependencies=[Depends(require_dashboard_auth)])
def list_jobs(
    q: str = "",
    category: str = "",
    location: str = "",
    verification_status: str = "",
    listing_status: str = "",
    limit: int = Query(default=100, ge=1, le=500),
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if q:
        clauses.append("(LOWER(title) LIKE ? OR LOWER(employer_name) LIKE ? OR LOWER(description) LIKE ?)")
        like = f"%{q.lower()}%"
        params.extend([like, like, like])
    if category:
        clauses.append("category = ?")
        params.append(category)
    if location:
        clauses.append("LOWER(location) LIKE ?")
        params.append(f"%{location.lower()}%")
    if verification_status:
        clauses.append("verification_status = ?")
        params.append(verification_status)
    if listing_status:
        clauses.append("listing_status = ?")
        params.append(listing_status)

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = f"SELECT * FROM jobs {where} ORDER BY discovered_at DESC, id DESC LIMIT ?"
    params.append(limit)

    with get_conn() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


# ---------------- Content Studio & Approval Queue ----------------

@app.get("/api/drafts", dependencies=[Depends(require_dashboard_auth)])
def list_drafts(approval_status: str = "") -> list[dict[str, Any]]:
    with get_conn() as conn:
        if approval_status:
            rows = conn.execute(
                "SELECT * FROM content_drafts WHERE approval_status = ? ORDER BY updated_at DESC, id DESC",
                (approval_status,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM content_drafts ORDER BY updated_at DESC, id DESC").fetchall()
    return [dict(r) for r in rows]


@app.post("/api/drafts/generate", dependencies=[Depends(require_dashboard_auth)])
def generate_draft(req: GenerateDraftRequest) -> dict[str, Any]:
    if req.post_type == "job_post":
        if not req.job_id:
            raise HTTPException(status_code=400, detail="job_id is required for job_post.")
        with get_conn() as conn:
            job = conn.execute("SELECT * FROM jobs WHERE id = ?", (req.job_id,)).fetchone()
            if not job:
                raise HTTPException(status_code=404, detail="Job not found.")
            job_dict = dict(job)
        if not is_publish_eligible(
            job_dict.get("verification_status", "uncertain"),
            job_dict.get("listing_status", "uncertain"),
        ):
            raise HTTPException(
                status_code=400,
                detail="Safeguard: Uncertain or non-active listings are kept out of the publish-ready content queue.",
            )
        draft = generate_job_draft(job_dict)
    else:
        with get_conn() as conn:
            rows = conn.execute(
                """
                SELECT * FROM jobs
                WHERE verification_status IN ('confirmed', 'partially_verified')
                  AND listing_status = 'active'
                ORDER BY discovered_at DESC LIMIT 6
                """
            ).fetchall()
            jobs = [dict(r) for r in rows]
        if req.post_type == "internship_roundup":
            internships = [j for j in jobs if "intern" in (j.get("employment_type", "") + j.get("title", "")).lower()]
            jobs = internships or jobs
        draft = generate_roundup_draft(jobs, post_type=req.post_type, topic=req.topic)

    now = utc_now_iso()
    with get_conn() as conn:
        cur = conn.execute(
            """
            INSERT INTO content_drafts (
                job_id, post_type, headline, caption, hashtags, cta,
                source_attribution, graphic_brief, graphic_path, original_url,
                verification_status, source_name, ai_provider, ai_model,
                approval_status, publish_status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending_review', 'not_published', ?, ?)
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
                now,
                now,
            ),
        )
        new_id = cur.lastrowid
        row = conn.execute("SELECT * FROM content_drafts WHERE id = ?", (new_id,)).fetchone()
    push_state_to_gist()
    return dict(row)


@app.patch("/api/drafts/{draft_id}", dependencies=[Depends(require_dashboard_auth)])
def update_draft(draft_id: int, req: DraftUpdateRequest) -> dict[str, Any]:
    allowed_statuses = {"draft", "pending_review", "approved", "rejected"}
    updates: dict[str, Any] = {}
    for field_name in ("headline", "caption", "hashtags", "cta", "graphic_brief"):
        val = getattr(req, field_name)
        if val is not None:
            updates[field_name] = val
    if req.approval_status is not None:
        if req.approval_status not in allowed_statuses:
            raise HTTPException(status_code=400, detail=f"Invalid approval_status. Allowed: {sorted(allowed_statuses)}")
        updates["approval_status"] = req.approval_status

    if not updates:
        raise HTTPException(status_code=400, detail="No fields supplied to update.")

    updates["updated_at"] = utc_now_iso()
    cols = ", ".join(f"{k} = ?" for k in updates)
    vals = list(updates.values()) + [draft_id]

    with get_conn() as conn:
        exists = conn.execute("SELECT id FROM content_drafts WHERE id = ?", (draft_id,)).fetchone()
        if not exists:
            raise HTTPException(status_code=404, detail="Draft not found.")
        conn.execute(f"UPDATE content_drafts SET {cols} WHERE id = ?", vals)
        row = conn.execute("SELECT * FROM content_drafts WHERE id = ?", (draft_id,)).fetchone()
    push_state_to_gist()
    return dict(row)


@app.post("/api/drafts/{draft_id}/regenerate", dependencies=[Depends(require_dashboard_auth)])
def regenerate_draft(draft_id: int) -> dict[str, Any]:
    with get_conn() as conn:
        existing = conn.execute("SELECT * FROM content_drafts WHERE id = ?", (draft_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="Draft not found.")
        existing_d = dict(existing)
        if existing_d.get("job_id"):
            job = conn.execute("SELECT * FROM jobs WHERE id = ?", (existing_d["job_id"],)).fetchone()
            if job:
                job_dict = dict(job)
                if not is_publish_eligible(
                    job_dict.get("verification_status", "uncertain"),
                    job_dict.get("listing_status", "uncertain"),
                ):
                    raise HTTPException(
                        status_code=400,
                        detail="Safeguard: Linked job is no longer eligible (uncertain or expired).",
                    )
                new_data = generate_job_draft(job_dict)
            else:
                new_data = generate_roundup_draft([], existing_d["post_type"])
        else:
            rows = conn.execute(
                """
                SELECT * FROM jobs
                WHERE verification_status IN ('confirmed','partially_verified')
                  AND listing_status = 'active'
                LIMIT 5
                """
            ).fetchall()
            new_data = generate_roundup_draft([dict(r) for r in rows], existing_d["post_type"])

        conn.execute(
            """
            UPDATE content_drafts
            SET headline = ?, caption = ?, hashtags = ?, cta = ?,
                graphic_brief = ?, graphic_path = ?, ai_provider = ?, ai_model = ?,
                approval_status = 'pending_review', updated_at = ?
            WHERE id = ?
            """,
            (
                new_data["headline"],
                new_data["caption"],
                new_data["hashtags"],
                new_data["cta"],
                new_data["graphic_brief"],
                new_data["graphic_path"],
                new_data["ai_provider"],
                new_data["ai_model"],
                utc_now_iso(),
                draft_id,
            ),
        )
        row = conn.execute("SELECT * FROM content_drafts WHERE id = ?", (draft_id,)).fetchone()
    push_state_to_gist()
    return dict(row)


@app.post("/api/drafts/{draft_id}/publish", dependencies=[Depends(require_dashboard_auth)])
def publish_draft_api(draft_id: int) -> dict[str, Any]:
    ok, message, post_urn = publish_approved_draft_via_api(draft_id)
    if not ok:
        raise HTTPException(status_code=400, detail=message)
    push_state_to_gist()
    return {"ok": True, "message": message, "linkedin_post_urn": post_urn}


@app.post("/api/drafts/{draft_id}/mark-manual-published", dependencies=[Depends(require_dashboard_auth)])
def mark_manual_published(draft_id: int, req: ManualPublishRequest) -> dict[str, Any]:
    with get_conn() as conn:
        draft = conn.execute("SELECT * FROM content_drafts WHERE id = ?", (draft_id,)).fetchone()
        if not draft:
            raise HTTPException(status_code=404, detail="Draft not found.")
        if draft["approval_status"] != "approved":
            raise HTTPException(
                status_code=400,
                detail="Safeguard: Approve the draft before marking it as published.",
            )
        if draft["publish_status"] in {"api_published", "manual_published"}:
            raise HTTPException(
                status_code=400,
                detail="Safeguard: Draft is already marked as published.",
            )
        now = utc_now_iso()
        conn.execute(
            """
            UPDATE content_drafts
            SET publish_status = 'manual_published',
                manual_published_note = ?,
                linkedin_post_urn = COALESCE(?, linkedin_post_urn),
                published_at = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (req.note[:400], req.linkedin_post_urn, now, now, draft_id),
        )
        row = conn.execute("SELECT * FROM content_drafts WHERE id = ?", (draft_id,)).fetchone()
    push_state_to_gist()
    return dict(row)


# ---------------- Analytics ----------------

@app.get("/api/analytics", dependencies=[Depends(require_dashboard_auth)])
def get_analytics() -> dict[str, Any]:
    with get_conn() as conn:
        jobs_discovered = conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]
        jobs_verified = conn.execute(
            "SELECT COUNT(*) FROM jobs WHERE verification_status IN ('confirmed', 'partially_verified') AND listing_status = 'active'"
        ).fetchone()[0]
        jobs_confirmed = conn.execute("SELECT COUNT(*) FROM jobs WHERE verification_status = 'confirmed'").fetchone()[0]
        jobs_uncertain = conn.execute("SELECT COUNT(*) FROM jobs WHERE verification_status = 'uncertain'").fetchone()[0]
        drafts_created = conn.execute("SELECT COUNT(*) FROM content_drafts").fetchone()[0]
        posts_approved = conn.execute(
            "SELECT COUNT(*) FROM content_drafts WHERE approval_status = 'approved'"
        ).fetchone()[0]
        posts_published = conn.execute(
            "SELECT COUNT(*) FROM content_drafts WHERE publish_status IN ('api_published', 'manual_published')"
        ).fetchone()[0]
        eng = conn.execute(
            """
            SELECT COALESCE(SUM(impressions),0) AS impressions,
                   COALESCE(SUM(likes),0) AS likes,
                   COALESCE(SUM(comments),0) AS comments,
                   COALESCE(SUM(shares),0) AS shares
            FROM content_drafts
            """
        ).fetchone()
    return {
        "jobs_discovered": jobs_discovered,
        "jobs_verified": jobs_verified,
        "jobs_confirmed": jobs_confirmed,
        "jobs_uncertain": jobs_uncertain,
        "drafts_created": drafts_created,
        "posts_approved": posts_approved,
        "posts_published": posts_published,
        "engagement": dict(eng) if eng else {"impressions": 0, "likes": 0, "comments": 0, "shares": 0},
    }


# ---------------- Settings & Job Sources ----------------

@app.get("/api/settings", dependencies=[Depends(require_dashboard_auth)])
def get_app_settings() -> dict[str, Any]:
    with get_conn() as conn:
        sources = [dict(r) for r in conn.execute("SELECT * FROM job_sources ORDER BY id").fetchall()]

    return {
        "brand_name": get_setting("brand_name", "Hiring Bhaiya"),
        "brand_tagline": get_setting("brand_tagline", ""),
        "brand_voice": get_setting("brand_voice", ""),
        "enabled_categories": get_setting("enabled_categories", DEFAULT_CATEGORIES),
        "enabled_locations": get_setting("enabled_locations", DEFAULT_LOCATIONS),
        "all_categories": DEFAULT_CATEGORIES,
        "all_locations": ALL_LOCATIONS,
        "experience_filter": get_setting("experience_filter", "0-2 years"),
        "ai": get_provider_health(),
        "ai_keys_masked": {
            "gemini": mask_secret(get_effective_key("gemini")),
            "openrouter": mask_secret(get_effective_key("openrouter")),
        },
        "linkedin": get_linkedin_status(),
        "sources": sources,
    }


@app.put("/api/settings", dependencies=[Depends(require_dashboard_auth)])
def update_app_settings(req: SettingsUpdateRequest) -> dict[str, Any]:
    if req.default_ai_provider is not None:
        if req.default_ai_provider not in {"template", "gemini", "openrouter"}:
            raise HTTPException(status_code=400, detail="Unsupported AI provider.")
        set_setting("default_ai_provider", req.default_ai_provider)
    if req.ai_daily_request_budget is not None:
        set_setting("ai_daily_request_budget", req.ai_daily_request_budget)
    if req.gemini_model is not None:
        set_setting("gemini_model", req.gemini_model.strip())
    if req.openrouter_model is not None:
        set_setting("openrouter_model", req.openrouter_model.strip())
    if req.gemini_api_key is not None and req.gemini_api_key.strip() != "":
        set_setting("gemini_api_key_override", req.gemini_api_key.strip())
    if req.openrouter_api_key is not None and req.openrouter_api_key.strip() != "":
        set_setting("openrouter_api_key_override", req.openrouter_api_key.strip())
    if req.enabled_categories is not None:
        set_setting("enabled_categories", req.enabled_categories)
    if req.enabled_locations is not None:
        set_setting("enabled_locations", req.enabled_locations)
    if req.experience_filter is not None:
        set_setting("experience_filter", req.experience_filter)
    if req.brand_tagline is not None:
        set_setting("brand_tagline", req.brand_tagline)
    if req.brand_voice is not None:
        set_setting("brand_voice", req.brand_voice)
    if req.linkedin_enabled is not None:
        set_setting("linkedin_enabled", req.linkedin_enabled)
    if req.linkedin_organization_urn is not None:
        set_setting("linkedin_organization_urn", req.linkedin_organization_urn.strip())
    push_state_to_gist()
    return get_app_settings()


@app.post("/api/sources", dependencies=[Depends(require_dashboard_auth)])
def add_source(req: JobSourceCreate) -> dict[str, Any]:
    bid = req.board_identifier.strip()
    if req.source_type == "rss":
        bid = _validate_rss_url(bid)

    now = utc_now_iso()
    with get_conn() as conn:
        try:
            cur = conn.execute(
                """
                INSERT INTO job_sources(name, source_type, board_identifier, employer_name, enabled, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (req.name, req.source_type, bid, req.employer_name, 1 if req.enabled else 0, req.notes, now),
            )
        except Exception:
            raise HTTPException(status_code=409, detail="This source already exists.")
        row = conn.execute("SELECT * FROM job_sources WHERE id = ?", (cur.lastrowid,)).fetchone()
    push_state_to_gist()
    return dict(row)


@app.patch("/api/sources/{source_id}", dependencies=[Depends(require_dashboard_auth)])
def toggle_source(source_id: int, req: JobSourceToggle) -> dict[str, Any]:
    with get_conn() as conn:
        row = conn.execute("SELECT id FROM job_sources WHERE id = ?", (source_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Source not found.")
        conn.execute("UPDATE job_sources SET enabled = ? WHERE id = ?", (1 if req.enabled else 0, source_id))
        updated = conn.execute("SELECT * FROM job_sources WHERE id = ?", (source_id,)).fetchone()
    push_state_to_gist()
    return dict(updated)


# ---------------- LinkedIn Official OAuth Endpoints ----------------

@app.get("/api/linkedin/status", dependencies=[Depends(require_dashboard_auth)])
def linkedin_status() -> dict[str, Any]:
    return get_linkedin_status()


@app.get("/api/linkedin/connect", dependencies=[Depends(require_dashboard_auth)])
def linkedin_connect():
    url, _state, err = build_oauth_authorize_url()
    if err or not url:
        raise HTTPException(status_code=400, detail=err or "Cannot build OAuth URL.")
    return {"authorize_url": url}


@app.get("/api/linkedin/callback")
def linkedin_callback(code: str = "", state: str = "", error: str = ""):
    if error:
        return RedirectResponse(url=f"/?linkedin_error={quote(error)}")
    ok_state, state_msg = verify_oauth_state(state)
    if not ok_state:
        raise HTTPException(status_code=400, detail=state_msg)
    if not code:
        raise HTTPException(status_code=400, detail="Missing OAuth code.")
    ok, msg = exchange_code_for_token(code)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)
    return RedirectResponse(url="/?linkedin_connected=1")
