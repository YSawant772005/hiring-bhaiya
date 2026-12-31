"""Official Meta Instagram Graph API publishing module (disabled by default).

COMPLIANCE & SECURITY:
- Uses ONLY Meta's official Graph API (`graph.facebook.com/v21.0`).
- Never asks for or stores an Instagram password, OTP, or session cookie.
- Never uses browser bots or unofficial private APIs.
- Disabled until INSTAGRAM_AUTOPUBLISH_ENABLED=true, INSTAGRAM_USER_ID,
  and INSTAGRAM_ACCESS_TOKEN are set in environment variables.
"""

from __future__ import annotations

import os
import time
from typing import Any

import httpx

GRAPH_API_BASE = "https://graph.facebook.com/v21.0"


def get_instagram_config() -> dict[str, Any]:
    enabled = os.getenv("INSTAGRAM_AUTOPUBLISH_ENABLED", "false").strip().lower() in {"1", "true", "yes", "on"}
    ig_user_id = os.getenv("INSTAGRAM_USER_ID", "").strip()
    access_token = os.getenv("INSTAGRAM_ACCESS_TOKEN", "").strip()
    ready = bool(enabled and ig_user_id and access_token)
    return {
        "enabled": enabled,
        "ig_user_id_set": bool(ig_user_id),
        "token_set": bool(access_token),
        "ready": ready,
        "mode": "official_graph_api" if ready else "disabled",
    }


def _wait_for_container(client: httpx.Client, creation_id: str, token: str, timeout_s: int = 120) -> tuple[bool, str]:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        resp = client.get(
            f"{GRAPH_API_BASE}/{creation_id}",
            params={"fields": "status_code,status", "access_token": token},
        )
        resp.raise_for_status()
        data = resp.json()
        code = data.get("status_code")
        if code == "FINISHED":
            return True, "FINISHED"
        if code == "ERROR":
            return False, f"Container error: {data.get('status') or data}"
        time.sleep(5)
    return False, "Timed out waiting for Instagram media container to finish processing."


def publish_image_post(image_url: str, caption: str) -> tuple[bool, str, str | None]:
    """Publish a 1080x1080 public HTTPS image post via official Instagram Graph API."""
    cfg = get_instagram_config()
    if not cfg["ready"]:
        return False, "Instagram Graph API disabled or missing INSTAGRAM_USER_ID / INSTAGRAM_ACCESS_TOKEN.", None

    ig_user_id = os.environ["INSTAGRAM_USER_ID"].strip()
    token = os.environ["INSTAGRAM_ACCESS_TOKEN"].strip()

    try:
        with httpx.Client(timeout=30) as client:
            c_resp = client.post(
                f"{GRAPH_API_BASE}/{ig_user_id}/media",
                data={"image_url": image_url, "caption": caption[:2200], "access_token": token},
            )
            c_resp.raise_for_status()
            creation_id = c_resp.json().get("id")
            if not creation_id:
                return False, "Instagram API did not return a creation id.", None

            ok, status = _wait_for_container(client, creation_id, token, timeout_s=60)
            if not ok:
                return False, status, None

            p_resp = client.post(
                f"{GRAPH_API_BASE}/{ig_user_id}/media_publish",
                data={"creation_id": creation_id, "access_token": token},
            )
            p_resp.raise_for_status()
            media_id = p_resp.json().get("id")
            return True, "Published image post to Instagram via official Graph API.", media_id
    except httpx.HTTPError as exc:
        return False, f"Instagram Graph API error: {exc}", None


def publish_reel(video_url: str, caption: str, share_to_feed: bool = True) -> tuple[bool, str, str | None]:
    """Publish a public HTTPS 9:16 H.264+AAC MP4 Reel via official Instagram Graph API."""
    cfg = get_instagram_config()
    if not cfg["ready"]:
        return False, "Instagram Graph API disabled or missing INSTAGRAM_USER_ID / INSTAGRAM_ACCESS_TOKEN.", None

    ig_user_id = os.environ["INSTAGRAM_USER_ID"].strip()
    token = os.environ["INSTAGRAM_ACCESS_TOKEN"].strip()

    try:
        with httpx.Client(timeout=45) as client:
            c_resp = client.post(
                f"{GRAPH_API_BASE}/{ig_user_id}/media",
                data={
                    "media_type": "REELS",
                    "video_url": video_url,
                    "caption": caption[:2200],
                    "share_to_feed": "true" if share_to_feed else "false",
                    "access_token": token,
                },
            )
            c_resp.raise_for_status()
            creation_id = c_resp.json().get("id")
            if not creation_id:
                return False, "Instagram API did not return a Reel creation id.", None

            ok, status = _wait_for_container(client, creation_id, token, timeout_s=180)
            if not ok:
                return False, status, None

            p_resp = client.post(
                f"{GRAPH_API_BASE}/{ig_user_id}/media_publish",
                data={"creation_id": creation_id, "access_token": token},
            )
            p_resp.raise_for_status()
            media_id = p_resp.json().get("id")
            return True, "Published Reel to Instagram via official Graph API.", media_id
    except httpx.HTTPError as exc:
        return False, f"Instagram Graph API error: {exc}", None


def add_comment(media_id: str, message: str) -> tuple[bool, str]:
    """Post a comment (e.g. direct official employer apply links) on a published IG media item."""
    cfg = get_instagram_config()
    if not cfg["ready"]:
        return False, "Instagram Graph API disabled."
    token = os.environ["INSTAGRAM_ACCESS_TOKEN"].strip()
    try:
        with httpx.Client(timeout=20) as client:
            resp = client.post(
                f"{GRAPH_API_BASE}/{media_id}/comments",
                data={"message": message[:2200], "access_token": token},
            )
            resp.raise_for_status()
            return True, "Comment added."
    except httpx.HTTPError as exc:
        return False, f"Comment error: {exc}"
