"""Comprehensive resilience, security, lazy graphics, state sync, and CLI tests."""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app import cli, config, database
from app.main import app
from app.services import content, linkedin, pipeline, state_sync


@pytest.fixture()
def isolated_env(tmp_path, monkeypatch):
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    test_db = data_dir / "test_resilience.db"
    monkeypatch.setattr(config.settings, "data_dir", data_dir)
    monkeypatch.setattr(config.settings, "database_url", f"sqlite:///{test_db.as_posix()}")
    monkeypatch.setattr(config.settings, "enable_live_discovery", False)
    monkeypatch.setattr(config.settings, "dashboard_passcode", "")
    monkeypatch.setattr(config.settings, "automation_api_token", "")
    monkeypatch.setattr(config.settings, "state_sync_gist_id", "")
    monkeypatch.setattr(config.settings, "state_sync_github_token", "")
    monkeypatch.setattr(config.settings, "linkedin_enabled", False)
    monkeypatch.setattr(config.settings, "linkedin_client_id", "")
    monkeypatch.setattr(config.settings, "linkedin_client_secret", "")
    pipeline.reset_shutdown_event()
    database.init_db()
    yield data_dir
    pipeline.shutdown_pipeline(timeout=3.0)


def test_config_port_and_data_dir_resolution(tmp_path, monkeypatch):
    monkeypatch.setenv("PORT", "9123")
    monkeypatch.setenv("APP_PORT", "8000")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "custom_data"))
    monkeypatch.delenv("DATABASE_URL", raising=False)

    s = config.Settings()
    assert s.app_port == 9123
    assert s.data_dir == tmp_path / "custom_data"
    assert s.database_url == ""
    assert s.sqlite_path == tmp_path / "custom_data" / "hiring_bhaiya.db"


def test_checkpointed_resume_after_stage2_and_stage3_interruptions(isolated_env, monkeypatch):
    # Stage-2 interruption: trigger shutdown after 2 jobs verified
    orig_classify = pipeline.classify_verification
    seen_calls = {"count": 0}

    def interrupting_classify(**kwargs):
        seen_calls["count"] += 1
        res = orig_classify(**kwargs)
        if seen_calls["count"] == 2:
            pipeline._shutdown_event.set()
        return res

    monkeypatch.setattr(pipeline, "classify_verification", interrupting_classify)
    interrupted_run = pipeline.run_daily_pipeline(
        include_sample=True,
        verify_links=False,
        generate_drafts=True,
        max_drafts=3,
    )
    assert interrupted_run["status"] == "interrupted"
    assert interrupted_run["current_stage"] == "verify_dedup"
    assert interrupted_run["records_verified"] == 2

    with database.get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM content_drafts").fetchone()[0] == 0

    # Clear shutdown & restore classify, then resume Stage 2 -> Stage 3
    pipeline.reset_shutdown_event()
    monkeypatch.setattr(pipeline, "classify_verification", orig_classify)

    # Now interrupt inside Stage 3 after 1 draft is created
    orig_gen_draft = pipeline.generate_job_draft
    draft_calls = {"count": 0}

    def interrupting_gen_draft(job_dict, idempotency_key=None):
        draft_calls["count"] += 1
        res = orig_gen_draft(job_dict, idempotency_key=idempotency_key)
        if draft_calls["count"] == 1:
            pipeline._shutdown_event.set()
        return res

    monkeypatch.setattr(pipeline, "generate_job_draft", interrupting_gen_draft)
    interrupted_s3 = pipeline.run_daily_pipeline(
        include_sample=True,
        verify_links=False,
        generate_drafts=True,
        max_drafts=3,
        existing_run_id=interrupted_run["run_id"],
        resume=True,
    )
    assert interrupted_s3["status"] == "interrupted"
    assert interrupted_s3["current_stage"] == "generate_drafts"
    assert interrupted_s3["records_verified"] == 5
    assert interrupted_s3["records_drafts_created"] == 1

    with database.get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 5
        assert conn.execute("SELECT COUNT(*) FROM content_drafts").fetchone()[0] == 1

    # Resume again to finish remaining 2 drafts cleanly with zero duplicates
    pipeline.reset_shutdown_event()
    monkeypatch.setattr(pipeline, "generate_job_draft", orig_gen_draft)
    completed = pipeline.run_daily_pipeline(
        include_sample=True,
        verify_links=False,
        generate_drafts=True,
        max_drafts=3,
        existing_run_id=interrupted_run["run_id"],
        resume=True,
    )
    assert completed["status"] == "completed"
    assert completed["records_verified"] == 5
    assert completed["records_duplicates"] == 0
    assert completed["records_drafts_created"] == 3

    with database.get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 5
        assert conn.execute("SELECT COUNT(*) FROM content_drafts").fetchone()[0] == 3


def test_startup_recovers_stale_running_run_and_nonblocking_start_conflict(isolated_env, monkeypatch):
    # Pre-insert a stale 'running' run left by a simulated process crash
    with database.get_conn() as conn:
        conn.execute(
            """
            INSERT INTO runs(run_id, started_at, status, current_stage, stages_json, checkpoint_json)
            VALUES ('run-crashed-1', '2026-01-01T00:00:00+00:00', 'running', 'verify_dedup',
                    '{"discover":"completed","verify_dedup":"in_progress","generate_drafts":"pending"}',
                    '{"completed_source_ids":[1],"candidates":[],"processed_dedup_keys":[],"eligible_job_ids":[]}')
            """
        )

    with TestClient(app) as client:
        active_resp = client.get("/api/runs/active")
        assert active_resp.status_code == 200
        active_data = active_resp.json()
        assert active_data["active"] is None
        assert active_data["latest_interrupted"]["run_id"] == "run-crashed-1"
        assert active_data["latest_interrupted"]["status"] == "interrupted"

        # Slow down discovery slightly to deterministically test double-click & 409 conflict
        gate = threading.Event()
        entered = threading.Event()
        orig_fetch = pipeline.fetch_source_jobs

        def slow_fetch(src, timeout=None):
            if src["source_type"] == "sample":
                entered.set()
                gate.wait(timeout=3.0)
            return orig_fetch(src, timeout=timeout)

        monkeypatch.setattr(pipeline, "fetch_source_jobs", slow_fetch)

        r1 = client.post("/api/runs/start", json={"include_sample": True, "max_drafts": 2})
        assert r1.status_code == 202
        body1 = r1.json()
        assert body1["already_running"] is False
        run_id = body1["run"]["run_id"]

        assert entered.wait(timeout=2.0)

        # Second /api/runs/start returns 200 with already_running: true
        r2 = client.post("/api/runs/start", json={"include_sample": True, "max_drafts": 2})
        assert r2.status_code == 200
        assert r2.json()["already_running"] is True
        assert r2.json()["run"]["run_id"] == run_id

        # Synchronous POST /api/runs returns 409 Conflict while background run is active
        sync_conflict = client.post("/api/runs", json={"include_sample": True, "max_drafts": 2})
        assert sync_conflict.status_code == 409

        # Resume on already-running run also returns 409
        resume_conflict = client.post(f"/api/runs/{run_id}/resume")
        assert resume_conflict.status_code == 409

        # Retry on already-running run also returns 409
        retry_conflict = client.post(f"/api/runs/{run_id}/retry")
        assert retry_conflict.status_code == 409

        gate.set()

        # Poll until completed
        deadline = time.monotonic() + 5.0
        final = None
        while time.monotonic() < deadline:
            poll = client.get(f"/api/runs/{run_id}")
            assert poll.status_code == 200
            final = poll.json()
            if final["status"] == "completed":
                break
            time.sleep(0.05)

        assert final is not None
        assert final["status"] == "completed"
        assert final["records_drafts_created"] == 2

        # Resuming an already completed run rejects cleanly with 400
        res_done = client.post(f"/api/runs/{run_id}/resume")
        assert res_done.status_code == 400

        # Non-existent run returns 404
        assert client.get("/api/runs/does-not-exist").status_code == 404
        assert client.post("/api/runs/does-not-exist/resume").status_code == 404

        # Insert an interrupted run and test POST /api/runs/{run_id}/resume
        with database.get_conn() as conn:
            conn.execute(
                """
                INSERT INTO runs(run_id, started_at, status, current_stage, filters_json, stages_json, checkpoint_json)
                VALUES (
                    'run-http-resume', '2026-01-01T00:00:00+00:00', 'interrupted', 'generate_drafts',
                    '{"categories":[],"locations":[],"experience":"0-2 years","include_sample":true,"verify_links":false,"generate_drafts":true,"max_drafts":3}',
                    '{"discover":"completed","verify_dedup":"completed","generate_drafts":"in_progress"}',
                    '{"completed_source_ids":[1],"candidates":[],"processed_dedup_keys":[],"eligible_job_ids":[1,2,3]}'
                )
                """
            )
        resumed = client.post("/api/runs/run-http-resume/resume")
        assert resumed.status_code == 202
        assert resumed.json()["ok"] is True
        deadline2 = time.monotonic() + 5.0
        resumed_final = None
        while time.monotonic() < deadline2:
            poll = client.get("/api/runs/run-http-resume")
            assert poll.status_code == 200
            resumed_final = poll.json()
            if resumed_final["status"] == "completed":
                break
            time.sleep(0.05)
        assert resumed_final is not None and resumed_final["status"] == "completed"


def test_lazy_graphic_regeneration_and_collision_free_roundup(isolated_env):
    with TestClient(app) as client:
        run_res = client.post("/api/runs", json={"include_sample": True, "max_drafts": 2})
        assert run_res.status_code == 200

        drafts = client.get("/api/drafts").json()
        assert len(drafts) == 2
        job_draft = drafts[0]
        job_img_name = Path(job_draft["graphic_path"]).name
        job_img_file = content.get_generated_dir() / job_img_name
        assert job_img_file.exists()

        # Generate two roundups with different topics/types and verify unique filenames
        r1 = client.post(
            "/api/drafts/generate",
            json={"post_type": "daily_roundup", "topic": "Morning Picks A"},
        ).json()
        r2 = client.post(
            "/api/drafts/generate",
            json={"post_type": "daily_roundup", "topic": "Evening Picks B"},
        ).json()
        assert r1["graphic_path"] != r2["graphic_path"]
        roundup_file = content.get_generated_dir() / Path(r1["graphic_path"]).name
        assert roundup_file.exists()

        # Delete both PNGs from disk to simulate ephemeral container restart
        job_img_file.unlink()
        roundup_file.unlink()
        assert not job_img_file.exists()
        assert not roundup_file.exists()

        # Requesting /generated/{filename} lazily regenerates both PNGs
        resp_job = client.get(job_draft["graphic_path"])
        assert resp_job.status_code == 200
        assert resp_job.headers["content-type"] == "image/png"
        assert job_img_file.exists()

        resp_roundup = client.get(r1["graphic_path"])
        assert resp_roundup.status_code == 200
        assert resp_roundup.headers["content-type"] == "image/png"
        assert roundup_file.exists()

        # Path traversal & missing file checks
        assert client.get("/generated/..%2Fsecrets.png").status_code in (400, 404)
        assert client.get("/generated/nonexistent-card.png").status_code == 404


def test_state_sync_export_import_id_remapping_and_merge_precedence(isolated_env, tmp_path, monkeypatch):
    # Populate local DB and export snapshot
    database.set_setting("gemini_api_key_override", "SECRET_GEMINI_KEY")
    database.set_setting("openrouter_api_key_override", "SECRET_OPENROUTER_KEY")
    database.set_setting("linkedin_oauth_state", {"state": "secret-csrf", "created_at": database.utc_now_iso()})

    pipeline.run_daily_pipeline(include_sample=True, verify_links=False, generate_drafts=True, max_drafts=2)
    with database.get_conn() as conn:
        first_draft = conn.execute("SELECT * FROM content_drafts ORDER BY id LIMIT 1").fetchone()
        conn.execute(
            """
            UPDATE content_drafts
            SET approval_status = 'approved',
                publish_status = 'manual_published',
                published_at = '2026-06-01T10:00:00+00:00',
                updated_at = '2026-06-01T10:00:00+00:00'
            WHERE id = ?
            """,
            (first_draft["id"],),
        )

    exported = state_sync.export_state_dict()
    assert "gemini_api_key_override" not in exported["app_settings"]
    assert "openrouter_api_key_override" not in exported["app_settings"]
    assert "linkedin_oauth_state" not in exported["app_settings"]
    assert "linkedin_tokens" not in exported
    assert all(d.get("job_dedup_key") for d in exported["content_drafts"])

    # Switch to a fresh target DB that ALREADY has a different job at id=1 so auto-increment IDs shift!
    target_db = tmp_path / "target_sync.db"
    monkeypatch.setattr(config.settings, "database_url", f"sqlite:///{target_db.as_posix()}")
    database.init_db()
    with database.get_conn() as conn:
        conn.execute(
            """
            INSERT INTO jobs(
                employer_name, title, original_url, normalized_url, source_name,
                source_type, dedup_key, verification_status, listing_status,
                discovered_at, last_checked_at
            ) VALUES (
                'OffsetCorp', 'Offset Role', 'https://example.com/offset', 'https://example.com/offset',
                'Offset', 'sample', 'offset-dedup-0001', 'partially_verified', 'active',
                '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00'
            )
            """
        )

    counts = state_sync.import_state_dict(exported)
    assert counts["content_drafts"] == 2

    with database.get_conn() as conn:
        remapped_draft = conn.execute(
            """
            SELECT d.*, j.dedup_key
            FROM content_drafts d
            JOIN jobs j ON d.job_id = j.id
            WHERE d.publish_status = 'manual_published'
            """
        ).fetchone()
        assert remapped_draft is not None
        assert remapped_draft["job_id"] > 1
        assert remapped_draft["idempotency_key"] == f"job-post-{remapped_draft['job_id']}"
        assert remapped_draft["dedup_key"] == exported["content_drafts"][0]["job_dedup_key"]

    # Merge precedence: incoming newer timestamp with downgraded publish/approval MUST NOT overwrite published draft
    downgrade_payload = json.loads(json.dumps(exported))
    for d in downgrade_payload["content_drafts"]:
        if d["publish_status"] == "manual_published":
            d["publish_status"] = "not_published"
            d["approval_status"] = "pending_review"
            d["headline"] = "Updated Headline Winner"
            d["updated_at"] = "2099-01-01T00:00:00+00:00"

    state_sync.import_state_dict(downgrade_payload)
    with database.get_conn() as conn:
        merged = conn.execute(
            "SELECT * FROM content_drafts WHERE id = ?",
            (remapped_draft["id"],),
        ).fetchone()
        assert merged["publish_status"] == "manual_published"
        assert merged["approval_status"] == "approved"
        assert merged["headline"] == "Updated Headline Winner"

    # Best-effort Gist sync resilience: failure never crashes
    monkeypatch.setattr(config.settings, "state_sync_gist_id", "gist123")
    monkeypatch.setattr(config.settings, "state_sync_github_token", "ghp_test")

    def failing_client(*args, **kwargs):
        raise httpx.ConnectError("network down")

    monkeypatch.setattr(state_sync.httpx, "Client", failing_client)
    assert state_sync.pull_state_from_gist() is False
    assert state_sync.push_state_to_gist() is False


def test_dashboard_passcode_auth_and_automation_token(isolated_env, monkeypatch):
    monkeypatch.setattr(config.settings, "dashboard_passcode", "top-secret-pass")
    monkeypatch.setattr(config.settings, "automation_api_token", "ci-auto-token-xyz")

    with TestClient(app) as client:
        # Public endpoints remain accessible
        assert client.get("/").status_code == 200
        assert client.get("/api/health").status_code == 200
        status_unauth = client.get("/api/auth/status").json()
        assert status_unauth == {"passcode_required": True, "authenticated": False}

        # Sensitive read/write endpoints blocked without auth
        assert client.get("/api/settings").status_code == 401
        assert client.get("/api/jobs").status_code == 401
        assert client.get("/api/drafts").status_code == 401
        assert client.get("/api/analytics").status_code == 401
        assert client.get("/api/runs").status_code == 401
        assert client.get("/api/state/export").status_code == 401
        assert client.get("/generated/job-1.png").status_code == 401

        # Automation token works on run & state routes, NOT on dashboard settings/drafts
        auto_headers = {"Authorization": "Bearer ci-auto-token-xyz"}
        assert client.get("/api/runs", headers=auto_headers).status_code == 200
        assert client.get("/api/state/export", headers=auto_headers).status_code == 200
        assert client.get("/api/settings", headers=auto_headers).status_code == 401
        assert client.get("/api/drafts", headers=auto_headers).status_code == 401

        # Wrong passcode fails 401
        bad_verify = client.post("/api/auth/verify", json={"passcode": "wrong"})
        assert bad_verify.status_code == 401

        # Valid passcode sets HttpOnly session cookie
        good_verify = client.post("/api/auth/verify", json={"passcode": "top-secret-pass"})
        assert good_verify.status_code == 200
        assert "hb_session=" in good_verify.headers.get("set-cookie", "")
        assert client.get("/api/auth/status").json()["authenticated"] is True
        assert client.get("/api/settings").status_code == 200

        # X-Dashboard-Passcode header works without cookies too
        clean_client = TestClient(app)
        assert clean_client.get("/api/settings").status_code == 401
        assert clean_client.get("/api/settings", headers={"X-Dashboard-Passcode": "top-secret-pass"}).status_code == 200


def test_ssrf_rss_validation_and_draft_eligibility_gate(isolated_env):
    with TestClient(app) as client:
        bad_urls = [
            "http://boards.example.org/jobs.rss",
            "https://localhost/jobs.rss",
            "https://internal.local/jobs.rss",
            "https://127.0.0.1/jobs.rss",
            "https://169.254.169.254/latest/meta-data",
            "https://10.0.0.5/jobs.rss",
            "https://192.168.1.10/jobs.rss",
            "https://[::1]/jobs.rss",
            "https://2130706433/jobs.rss",
            "https://0x7f000001/jobs.rss",
            "https://0177.0.0.1/jobs.rss",
        ]
        for idx, url in enumerate(bad_urls):
            resp = client.post(
                "/api/sources",
                json={"name": f"Bad RSS {idx}", "source_type": "rss", "board_identifier": url},
            )
            assert resp.status_code == 400, f"Expected 400 for {url}, got {resp.status_code}"

        good = client.post(
            "/api/sources",
            json={"name": "Valid RSS", "source_type": "rss", "board_identifier": "https://boards.example.org/jobs.rss"},
        )
        assert good.status_code == 200

        # Insert an expired job (even with verification_status='confirmed') and an uncertain job
        with database.get_conn() as conn:
            conn.execute(
                """
                INSERT INTO jobs(
                    employer_name, title, original_url, normalized_url, source_name,
                    source_type, dedup_key, verification_status, listing_status,
                    discovered_at, last_checked_at
                ) VALUES
                ('ExpCo', 'Closed Role', 'https://boards.greenhouse.io/exp/jobs/1', 'https://boards.greenhouse.io/exp/jobs/1',
                 'GH', 'greenhouse', 'exp-key-1', 'confirmed', 'expired',
                 '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00'),
                ('UncCo', 'Uncertain Role', 'https://boards.greenhouse.io/unc/jobs/2', 'https://boards.greenhouse.io/unc/jobs/2',
                 'GH', 'greenhouse', 'unc-key-2', 'uncertain', 'active',
                 '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')
                """
            )
            exp_id = conn.execute("SELECT id FROM jobs WHERE dedup_key = 'exp-key-1'").fetchone()[0]
            unc_id = conn.execute("SELECT id FROM jobs WHERE dedup_key = 'unc-key-2'").fetchone()[0]

        assert client.post("/api/drafts/generate", json={"post_type": "job_post", "job_id": exp_id}).status_code == 400
        assert client.post("/api/drafts/generate", json={"post_type": "job_post", "job_id": unc_id}).status_code == 400


def test_crashed_failed_run_resumes_to_completed_and_gist_running_recovered(isolated_env, monkeypatch):
    # 1. Simulate a crash mid-Stage-3 producing status='failed' and 'Pipeline error: ...'
    orig_gen = pipeline.generate_job_draft
    boom = {"triggered": False}

    def crashing_gen(job_dict, idempotency_key=None):
        if not boom["triggered"]:
            boom["triggered"] = True
            raise RuntimeError("Simulated sudden crash")
        return orig_gen(job_dict, idempotency_key=idempotency_key)

    monkeypatch.setattr(pipeline, "generate_job_draft", crashing_gen)
    failed_run = pipeline.run_daily_pipeline(include_sample=True, verify_links=False, generate_drafts=True, max_drafts=2)
    assert failed_run["status"] == "failed"
    assert any("Pipeline error:" in e for e in json.loads(failed_run["errors_json"]))

    # Resume cleanly -> prior fatal 'Pipeline error:' is cleared and final status is 'completed' (not 'partial')
    monkeypatch.setattr(pipeline, "generate_job_draft", orig_gen)
    resumed = pipeline.run_daily_pipeline(
        include_sample=True,
        verify_links=False,
        generate_drafts=True,
        max_drafts=2,
        existing_run_id=failed_run["run_id"],
        resume=True,
    )
    assert resumed["status"] == "completed"
    assert json.loads(resumed["errors_json"]) == []
    assert resumed["records_drafts_created"] == 2

    # 2. Verify lifespan recovers stale 'running' rows pulled from Gist snapshot
    def fake_pull():
        state_sync.import_state_dict(
            {
                "runs": [
                    {
                        "run_id": "run-gist-stale",
                        "started_at": "2026-01-01T00:00:00+00:00",
                        "status": "running",
                        "current_stage": "verify_dedup",
                    }
                ]
            }
        )
        return True

    monkeypatch.setattr("app.main.pull_state_from_gist", fake_pull)
    with TestClient(app) as client:
        active = client.get("/api/runs/active").json()
        assert active["active"] is None
        assert active["latest_interrupted"]["run_id"] == "run-gist-stale"
        assert active["latest_interrupted"]["status"] == "interrupted"


def test_oauth_csrf_state_verification(isolated_env, monkeypatch):
    monkeypatch.setattr(config.settings, "linkedin_enabled", True)
    monkeypatch.setattr(config.settings, "linkedin_client_id", "client-123")
    monkeypatch.setattr(config.settings, "linkedin_client_secret", "secret-456")
    database.set_setting("linkedin_enabled", True)

    with TestClient(app) as client:
        conn_resp = client.get("/api/linkedin/connect")
        assert conn_resp.status_code == 200
        auth_url = conn_resp.json()["authorize_url"]
        assert "state=" in auth_url

        stored = database.get_setting("linkedin_oauth_state")
        assert isinstance(stored, dict) and stored.get("state")
        valid_state = stored["state"]

        # Missing or wrong state must be rejected with 400
        assert client.get("/api/linkedin/callback?code=abc").status_code == 400
        assert client.get("/api/linkedin/callback?code=abc&state=wrong-csrf-state").status_code == 400

        # Re-issue a fresh state after invalid attempt consumed it
        client.get("/api/linkedin/connect")
        valid_state = database.get_setting("linkedin_oauth_state")["state"]

        # Expired state (> 15 min) must be rejected
        old_ts = (datetime.now(timezone.utc) - timedelta(minutes=20)).isoformat(timespec="seconds")
        database.set_setting("linkedin_oauth_state", {"state": valid_state, "created_at": old_ts})
        assert client.get(f"/api/linkedin/callback?code=abc&state={valid_state}").status_code == 400

        # Fresh valid state succeeds (with mocked token exchange)
        client.get("/api/linkedin/connect")
        valid_state = database.get_setting("linkedin_oauth_state")["state"]
        monkeypatch.setattr("app.main.exchange_code_for_token", lambda code: (True, "ok"))

        ok_cb = client.get(f"/api/linkedin/callback?code=abc&state={valid_state}", follow_redirects=False)
        assert ok_cb.status_code == 307
        assert "/?linkedin_connected=1" in ok_cb.headers["location"]

        # Replay of the same state is rejected
        assert client.get(f"/api/linkedin/callback?code=abc&state={valid_state}").status_code == 400


def test_cli_daily_run_state_export_import_and_trigger_cloud(isolated_env, tmp_path, monkeypatch):
    export_dir = tmp_path / "cli_out"
    rc = cli.main(["daily-run", "--locations", "all", "--max-drafts", "3", "--provider", "template", "--export-dir", str(export_dir)])
    assert rc == 0
    assert (export_dir / "run_summary.md").exists()
    assert (export_dir / "drafts_export.json").exists()
    exported_json = json.loads((export_dir / "drafts_export.json").read_text(encoding="utf-8"))
    assert len(exported_json["drafts"]) == 3

    state_file = tmp_path / "backup" / "state.json"
    assert cli.main(["export-state", "--out", str(state_file)]) == 0
    assert state_file.exists()

    new_db = tmp_path / "reimported.db"
    monkeypatch.setattr(config.settings, "database_url", f"sqlite:///{new_db.as_posix()}")
    assert cli.main(["import-state", "--in", str(state_file)]) == 0
    with database.get_conn() as conn:
        assert conn.execute("SELECT COUNT(*) FROM content_drafts").fetchone()[0] == 3

    # Mocked httpx for trigger-cloud
    monkeypatch.setenv("DASHBOARD_URL", "https://hiring-bhaiya.onrender.com")
    monkeypatch.setenv("AUTOMATION_API_TOKEN", "cloud-token")

    call_seq = {"polls": 0}

    class FakeResp:
        def __init__(self, status_code: int, payload: dict):
            self.status_code = status_code
            self._payload = payload
            self.text = json.dumps(payload)

        def json(self):
            return self._payload

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url, headers=None):
            if url.endswith("/api/health"):
                return FakeResp(200, {"ok": True})
            call_seq["polls"] += 1
            if call_seq["polls"] == 1:
                return FakeResp(200, {"run_id": "run-cloud-1", "status": "running"})
            return FakeResp(
                200,
                {
                    "run_id": "run-cloud-1",
                    "status": "completed",
                    "records_discovered": 10,
                    "records_verified": 8,
                    "records_duplicates": 2,
                    "records_drafts_created": 5,
                    "summary": "Done",
                    "errors": [],
                },
            )

        def post(self, url, headers=None, json=None):
            assert headers and headers.get("Authorization") == "Bearer cloud-token"
            return FakeResp(202, {"already_running": False, "run": {"run_id": "run-cloud-1", "status": "running"}})

    monkeypatch.setattr(cli.httpx, "Client", FakeClient)
    monkeypatch.setattr(cli.time, "sleep", lambda _s: None)
    assert cli.main(["trigger-cloud", "--timeout", "60"]) == 0
