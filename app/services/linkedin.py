"""Official LinkedIn OAuth 2.0 integration scaffold + Manual Fallback mode.

IMPORTANT SECURITY & COMPLIANCE NOTES:
- Never asks for or stores a LinkedIn password or OTP.
- Never uses browser scraping or unofficial posting endpoints.
- Disabled by default until LINKEDIN_ENABLED=true and your developer app is
  approved for LinkedIn's Community Management API (`w_organization_social`).
- Every post MUST be explicitly approved (`approval_status == 'approved'`)
  before publishing, and uses an idempotency key to prevent duplicate posts.
"""

from __future__ import annotations

import hmac
import secrets
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlencode

import httpx

from app.config import settings
from app.database import get_conn, get_setting, set_setting, utc_now_iso

AUTH_URL = "https://www.linkedin.com/oauth/v2/authorization"
TOKEN_URL = "https://www.linkedin.com/oauth/v2/accessToken"
POSTS_URL = "https://api.linkedin.com/rest/posts"
REQUIRED_SCOPES = ["w_organization_social", "r_organization_social"]
OAUTH_STATE_TTL_SECONDS = 15 * 60


def get_linkedin_status() -> dict[str, Any]:
    enabled = bool(get_setting("linkedin_enabled", settings.linkedin_enabled))
    org_urn = (get_setting("linkedin_organization_urn", "") or settings.linkedin_organization_urn).strip()
    configured = bool(settings.linkedin_client_id and settings.linkedin_client_secret)

    with get_conn() as conn:
        token_row = conn.execute(
            "SELECT organization_urn, scopes, expires_at, connected_at FROM linkedin_tokens WHERE id = 1"
        ).fetchone()

    connected = bool(token_row and token_row["connected_at"])
    mode = "official_api" if (enabled and configured and connected and org_urn) else "manual_fallback"

    return {
        "enabled": enabled,
        "credentials_configured": configured,
        "organization_urn": org_urn,
        "connected": connected,
        "mode": mode,
        "required_product": "Community Management API",
        "required_scopes": REQUIRED_SCOPES,
        "redirect_uri": settings.linkedin_redirect_uri,
        "token_expires_at": token_row["expires_at"] if token_row else None,
        "connected_at": token_row["connected_at"] if token_row else None,
        "message": (
            "Official LinkedIn Page API is active."
            if mode == "official_api"
            else "Manual mode active: copy-ready posts, graphics, and original links are generated for you to post directly on LinkedIn. Enable official API only after LinkedIn approves Community Management API access."
        ),
    }


def build_oauth_authorize_url() -> tuple[str | None, str | None, str | None]:
    """Build official LinkedIn OAuth URL and persist CSRF state. Returns (url, state, error)."""
    status = get_linkedin_status()
    if not status["enabled"]:
        return None, None, "LinkedIn API integration is disabled (LINKEDIN_ENABLED=false). Use manual mode or enable after approval."
    if not status["credentials_configured"]:
        return None, None, "Missing LINKEDIN_CLIENT_ID / LINKEDIN_CLIENT_SECRET in .env."

    state = secrets.token_urlsafe(24)
    set_setting(
        "linkedin_oauth_state",
        {
            "state": state,
            "created_at": utc_now_iso(),
        },
    )
    params = {
        "response_type": "code",
        "client_id": settings.linkedin_client_id,
        "redirect_uri": settings.linkedin_redirect_uri,
        "state": state,
        "scope": " ".join(REQUIRED_SCOPES),
    }
    return f"{AUTH_URL}?{urlencode(params)}", state, None


def verify_oauth_state(received_state: str, ttl_seconds: int = OAUTH_STATE_TTL_SECONDS) -> tuple[bool, str]:
    """Verify OAuth CSRF state against persisted state using constant-time comparison."""
    if not (received_state or "").strip():
        return False, "Missing OAuth state parameter."

    stored = get_setting("linkedin_oauth_state")
    if not isinstance(stored, dict) or not stored.get("state"):
        return False, "No pending OAuth state found or state already consumed."

    # Single-use: clear stored state immediately upon verification attempt
    set_setting("linkedin_oauth_state", None)

    created_raw = stored.get("created_at") or ""
    try:
        created_dt = datetime.fromisoformat(created_raw)
        if created_dt.tzinfo is None:
            created_dt = created_dt.replace(tzinfo=timezone.utc)
        age_seconds = (datetime.now(timezone.utc) - created_dt).total_seconds()
    except Exception:
        return False, "Invalid stored OAuth state timestamp."

    if age_seconds < 0 or age_seconds > ttl_seconds:
        return False, "OAuth state expired (15-minute limit). Please restart LinkedIn connection."

    if not hmac.compare_digest(str(stored["state"]), str(received_state)):
        return False, "Invalid OAuth state (CSRF check failed)."

    return True, "ok"


def exchange_code_for_token(code: str) -> tuple[bool, str]:
    """Exchange OAuth authorization code for an access token and store locally."""
    if not settings.linkedin_client_id or not settings.linkedin_client_secret:
        return False, "Missing LinkedIn client credentials in .env."

    payload = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": settings.linkedin_redirect_uri,
        "client_id": settings.linkedin_client_id,
        "client_secret": settings.linkedin_client_secret,
    }
    try:
        with httpx.Client(timeout=15) as client:
            resp = client.post(TOKEN_URL, data=payload)
            resp.raise_for_status()
            data = resp.json()
    except httpx.HTTPError as exc:
        return False, f"OAuth token exchange failed: {exc}"

    token = data.get("access_token")
    if not token:
        return False, "LinkedIn response did not include an access_token."

    now = utc_now_iso()
    org_urn = (get_setting("linkedin_organization_urn", "") or settings.linkedin_organization_urn).strip()
    expires_in = data.get("expires_in")
    expires_at = f"+{expires_in}s from {now}" if expires_in else None

    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO linkedin_tokens(id, access_token, expires_at, organization_urn, scopes, connected_at, updated_at)
            VALUES (1, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                access_token = excluded.access_token,
                expires_at = excluded.expires_at,
                organization_urn = excluded.organization_urn,
                scopes = excluded.scopes,
                connected_at = excluded.connected_at,
                updated_at = excluded.updated_at
            """,
            (token, expires_at, org_urn, data.get("scope", " ".join(REQUIRED_SCOPES)), now, now),
        )
    return True, "Connected to LinkedIn via official OAuth."


def publish_approved_draft_via_api(draft_id: int) -> tuple[bool, str, str | None]:
    """Publish an explicitly approved draft through LinkedIn's official Posts API.

    Refuses to publish if:
    - draft is not explicitly approved
    - draft was already published (idempotency guard)
    - LinkedIn official API is disabled or not connected
    """
    with get_conn() as conn:
        draft = conn.execute("SELECT * FROM content_drafts WHERE id = ?", (draft_id,)).fetchone()
        if not draft:
            return False, "Draft not found.", None
        if draft["approval_status"] != "approved":
            return False, "Safeguard blocked: Draft must be explicitly APPROVED before publishing.", None
        if draft["publish_status"] in {"api_published", "manual_published"}:
            return False, "Safeguard blocked: Draft has already been published (duplicate prevented).", draft["linkedin_post_urn"]

        status = get_linkedin_status()
        if status["mode"] != "official_api":
            return (
                False,
                "Official LinkedIn API is not active. Use 'Mark as Manually Published' after posting directly on LinkedIn.",
                None,
            )

        token_row = conn.execute("SELECT access_token, organization_urn FROM linkedin_tokens WHERE id = 1").fetchone()
        access_token = token_row["access_token"] if token_row else None
        org_urn = (token_row["organization_urn"] if token_row else None) or status["organization_urn"]
        if not access_token or not org_urn:
            return False, "Missing OAuth token or organization URN.", None

    commentary = f"{draft['caption'].strip()}\n\n{draft['cta'].strip()}\n\n{draft['hashtags'].strip()}".strip()
    headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json",
        "X-Restli-Protocol-Version": "2.0.0",
        "Linkedin-Version": "202501",
    }
    body = {
        "author": org_urn,
        "commentary": commentary[:2900],
        "visibility": "PUBLIC",
        "distribution": {"feedDistribution": "MAIN_FEED"},
        "lifecycleState": "PUBLISHED",
    }

    try:
        with httpx.Client(timeout=20) as client:
            resp = client.post(POSTS_URL, headers=headers, json=body)
            resp.raise_for_status()
            post_urn = resp.headers.get("x-restli-id") or ""
    except httpx.HTTPError as exc:
        with get_conn() as conn:
            conn.execute(
                "UPDATE content_drafts SET publish_status = 'failed', updated_at = ? WHERE id = ?",
                (utc_now_iso(), draft_id),
            )
        return False, f"LinkedIn API publish error: {exc}", None

    now = utc_now_iso()
    with get_conn() as conn:
        conn.execute(
            """
            UPDATE content_drafts
            SET publish_status = 'api_published',
                linkedin_post_urn = ?,
                published_at = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (post_urn, now, now, draft_id),
        )
    return True, "Published to LinkedIn Company Page via official API.", post_urn
