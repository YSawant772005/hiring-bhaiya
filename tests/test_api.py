"""End-to-end API tests covering pipeline, approval safeguards, and LinkedIn manual mode."""

import pytest
from fastapi.testclient import TestClient

from app import config, database
from app.main import app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    test_db = tmp_path / "test_hb.db"
    monkeypatch.setattr(config.settings, "database_url", f"sqlite:///{test_db.as_posix()}")
    monkeypatch.setattr(config.settings, "enable_live_discovery", False)
    database.init_db()
    with TestClient(app) as c:
        yield c


def test_full_daily_run_idempotent_and_approval_safeguard(client):
    # 1. Health check
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["ok"] is True

    # 2. LinkedIn defaults to manual_fallback
    li = client.get("/api/linkedin/status").json()
    assert li["enabled"] is False
    assert li["mode"] == "manual_fallback"

    # 3. Trigger daily run using offline sample feed
    run1 = client.post(
        "/api/runs",
        json={
            "include_sample": True,
            "verify_links": False,
            "generate_drafts": True,
            "max_drafts": 3,
        },
    )
    assert run1.status_code == 200
    data1 = run1.json()
    assert data1["status"] == "completed"
    assert data1["records_discovered"] >= 5
    assert data1["records_drafts_created"] == 3

    # 4. Re-running should be idempotent (no duplicate drafts or jobs)
    run2 = client.post(
        "/api/runs",
        json={"include_sample": True, "verify_links": False, "generate_drafts": True, "max_drafts": 3},
    ).json()
    assert run2["records_duplicates"] >= 5
    assert run2["records_drafts_created"] == 0

    # 5. Draft safeguard: cannot publish or mark manual published BEFORE approval
    drafts = client.get("/api/drafts").json()
    assert len(drafts) == 3
    draft_id = drafts[0]["id"]

    blocked_manual = client.post(f"/api/drafts/{draft_id}/mark-manual-published", json={"note": "test"})
    assert blocked_manual.status_code == 400

    blocked_api = client.post(f"/api/drafts/{draft_id}/publish")
    assert blocked_api.status_code == 400

    # 6. Approve draft, then mark manually published
    approved = client.patch(f"/api/drafts/{draft_id}", json={"approval_status": "approved"})
    assert approved.status_code == 200
    assert approved.json()["approval_status"] == "approved"

    manual_ok = client.post(f"/api/drafts/{draft_id}/mark-manual-published", json={"note": "Posted manually"})
    assert manual_ok.status_code == 200
    assert manual_ok.json()["publish_status"] == "manual_published"

    # 7. Duplicate publish prevented
    dup = client.post(f"/api/drafts/{draft_id}/mark-manual-published", json={"note": "Again"})
    assert dup.status_code == 400

    # 8. Analytics reflect everything
    stats = client.get("/api/analytics").json()
    assert stats["jobs_discovered"] >= 5
    assert stats["posts_approved"] == 1
    assert stats["posts_published"] == 1


def test_secret_masking_in_settings(client):
    client.put("/api/settings", json={"gemini_api_key": "AIzaSySecretTestKey123456"})
    s = client.get("/api/settings").json()
    masked = s["ai_keys_masked"]["gemini"]
    assert "SecretTestKey" not in masked
    assert "••••" in masked
