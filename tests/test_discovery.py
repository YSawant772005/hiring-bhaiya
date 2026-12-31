"""Tests for modular job discovery parsers, Indian city/remote filters, and starter DB setup."""

import json
import sqlite3

import httpx

from app import config, database
from app.services.discovery import (
    RawJob,
    fetch_source_jobs,
    infer_category,
    matches_filters,
    parse_ashby_payload,
    parse_greenhouse_payload,
    parse_lever_payload,
    parse_rss_payload,
)


def test_parse_greenhouse():
    payload = {
        "jobs": [
            {
                "id": 42,
                "title": "Software Engineer Intern",
                "absolute_url": "https://boards.greenhouse.io/testco/jobs/42",
                "location": {"name": "Bengaluru, India"},
                "content": "<p>Great role for <b>freshers</b>.</p>",
            }
        ]
    }
    jobs = parse_greenhouse_payload(payload, "TestCo GH", "TestCo")
    assert len(jobs) == 1
    assert jobs[0].source_type == "greenhouse"
    assert "freshers" in jobs[0].description
    assert jobs[0].salary is None
    assert jobs[0].eligibility_criteria is None
    assert jobs[0].application_deadline is None


def test_parse_lever():
    payload = [
        {
            "id": "abc",
            "text": "Junior Data Analyst",
            "hostedUrl": "https://jobs.lever.co/testco/abc",
            "categories": {"location": "Pune", "commitment": "Full-time"},
            "workplaceType": "hybrid",
            "descriptionPlain": "SQL and Python analytics.",
        }
    ]
    jobs = parse_lever_payload(payload, "TestCo Lever", "TestCo")
    assert len(jobs) == 1
    assert jobs[0].employment_type == "Full-time"
    assert jobs[0].work_arrangement == "Hybrid"
    assert jobs[0].salary is None


def test_parse_ashby():
    payload = {
        "jobs": [
            {
                "id": "x1",
                "title": "Design Intern",
                "jobUrl": "https://jobs.ashbyhq.com/testco/x1",
                "location": "Remote",
                "isRemote": True,
                "employmentType": "Intern",
                "descriptionPlain": "Work with Figma.",
            }
        ]
    }
    jobs = parse_ashby_payload(payload, "TestCo Ashby", "TestCo")
    assert len(jobs) == 1
    assert jobs[0].work_arrangement == "Remote"
    assert jobs[0].application_deadline is None


def test_parse_rss():
    xml = """<?xml version="1.0"?>
    <rss version="2.0"><channel><title>Jobs</title>
    <item><title>Marketing Trainee</title><link>https://example.org/job/1</link><description>SEO role</description></item>
    </channel></rss>"""
    jobs = parse_rss_payload(xml, "Feed", "FeedOrg")
    assert len(jobs) == 1
    assert jobs[0].title == "Marketing Trainee"
    assert jobs[0].location == "Remote / Check Listing"
    assert jobs[0].salary is None
    assert jobs[0].eligibility_criteria is None
    assert jobs[0].application_deadline is None


def test_parse_rss_honest_location_tags_and_atom():
    rss_xml = """<?xml version="1.0"?>
    <rss version="2.0"><channel><title>Jobs</title>
    <item>
      <title>Backend Engineer</title>
      <link>https://example.org/job/1</link>
      <region>US Only</region>
      <description>Remote backend role</description>
    </item>
    <item>
      <title>QA Intern</title>
      <link>https://example.org/job/2</link>
      <location>Bengaluru, India</location>
      <description>Testing role</description>
    </item>
    <item>
      <title>Support Associate</title>
      <link>https://example.org/job/3</link>
      <country>Anywhere</country>
      <description>Support role</description>
    </item>
    </channel></rss>"""
    jobs = parse_rss_payload(rss_xml, "Feed", "FeedOrg")
    assert [j.location for j in jobs] == ["US Only", "Bengaluru, India", "Anywhere"]

    atom_xml = """<?xml version="1.0" encoding="utf-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <title>Atom Jobs</title>
      <entry>
        <title>Python Intern</title>
        <link href="https://example.org/atom/1"/>
        <id>atom-1</id>
        <summary>Build web APIs</summary>
      </entry>
      <entry>
        <title>Frontend Intern</title>
        <link href="https://example.org/atom/2"/>
        <id>atom-2</id>
        <location>Mumbai</location>
        <summary>Build React UI</summary>
      </entry>
    </feed>"""
    atom_jobs = parse_rss_payload(atom_xml, "AtomFeed", "AtomOrg")
    assert [j.location for j in atom_jobs] == ["Remote / Check Listing", "Mumbai"]


def test_category_and_filters():
    payload = {
        "jobs": [
            {
                "id": 1,
                "title": "Backend Intern",
                "absolute_url": "https://boards.greenhouse.io/a/jobs/1",
                "location": {"name": "Delhi NCR"},
                "content": "0-1 years fresher role",
            }
        ]
    }
    job = parse_greenhouse_payload(payload, "A", "A")[0]
    cat = infer_category(job.title, job.description)
    assert cat == "Internships and graduate programmes"
    assert matches_filters(job, cat, [cat], ["Delhi NCR"], "0-2 years") is True
    assert matches_filters(job, cat, [cat], ["Mumbai"], "0-2 years") is False


def test_city_aliases_and_pan_india_remote_filters():
    def _job(location: str, work_arrangement: str = "Unspecified") -> RawJob:
        return RawJob(
            employer_name="TestCo",
            title="Software Engineer",
            original_url="https://boards.greenhouse.io/testco/jobs/1",
            source_name="TestCo",
            source_type="greenhouse",
            location=location,
            work_arrangement=work_arrangement,
        )

    assert matches_filters(_job("Bangalore, Karnataka"), "Software and IT", [], ["Bengaluru"]) is True
    assert matches_filters(_job("Bombay, Maharashtra"), "Software and IT", [], ["Mumbai"]) is True
    assert matches_filters(_job("Gurugram, Haryana"), "Software and IT", [], ["Delhi NCR"]) is True
    assert matches_filters(_job("Noida"), "Software and IT", [], ["Delhi NCR"]) is True
    assert matches_filters(_job("Chennai, TN"), "Software and IT", [], ["Other Indian cities"]) is True

    # Pan-India remote inclusions and non-India exclusions
    assert matches_filters(_job("Remote - India", "Remote"), "Software and IT", [], ["Pan-India remote"]) is True
    assert matches_filters(_job("Anywhere", "Remote"), "Software and IT", [], ["Pan-India remote"]) is True
    assert matches_filters(_job("Worldwide", "Remote"), "Software and IT", [], ["Pan-India remote"]) is True
    assert matches_filters(_job("Remote (India / US)", "Remote"), "Software and IT", [], ["Pan-India remote"]) is True

    assert matches_filters(_job("Remote - US only", "Remote"), "Software and IT", [], ["Pan-India remote"]) is False
    assert matches_filters(_job("North America only", "Remote"), "Software and IT", [], ["Pan-India remote"]) is False
    assert matches_filters(_job("Remote (EU only)", "Remote"), "Software and IT", [], ["Pan-India remote"]) is False
    assert matches_filters(_job("UK only", "Remote"), "Software and IT", [], ["Pan-India remote"]) is False
    assert matches_filters(_job("San Francisco, CA", "Onsite"), "Software and IT", [], ["Pan-India remote"]) is False

    # Empty selected_locations keeps matching all locations
    assert matches_filters(_job("Remote - US only", "Remote"), "Software and IT", [], []) is True


def test_starter_boards_migration_and_recover_interrupted_runs(tmp_path, monkeypatch):
    test_db = tmp_path / "m2_db.sqlite"
    monkeypatch.setattr(config.settings, "database_url", f"sqlite:///{test_db.as_posix()}")

    # Simulate a legacy v1 database without runs.checkpoint_json and with stale postman enabled
    conn = sqlite3.connect(str(test_db))
    conn.executescript(
        """
        CREATE TABLE schema_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        INSERT INTO schema_meta(key, value) VALUES ('schema_version', '1');
        CREATE TABLE job_sources (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            source_type TEXT NOT NULL,
            board_identifier TEXT NOT NULL,
            employer_name TEXT,
            enabled INTEGER NOT NULL DEFAULT 1,
            notes TEXT DEFAULT '',
            last_fetched_at TEXT,
            last_status TEXT DEFAULT 'never',
            created_at TEXT NOT NULL,
            UNIQUE(source_type, board_identifier)
        );
        INSERT INTO job_sources (name, source_type, board_identifier, employer_name, enabled, notes, created_at)
        VALUES ('Postman (Lever Public Board)', 'lever', 'postman', 'Postman', 1, 'old', '2026-01-01T00:00:00+00:00');
        INSERT INTO job_sources (name, source_type, board_identifier, employer_name, enabled, notes, created_at)
        VALUES ('Sprinto (Lever)', 'lever', 'sprinto', 'Sprinto', 1, 'old', '2026-01-01T00:00:00+00:00');
        CREATE TABLE runs (
            run_id TEXT PRIMARY KEY,
            started_at TEXT NOT NULL,
            ended_at TEXT,
            status TEXT NOT NULL,
            current_stage TEXT NOT NULL,
            filters_json TEXT DEFAULT '{}',
            stages_json TEXT DEFAULT '{}',
            records_discovered INTEGER DEFAULT 0,
            records_verified INTEGER DEFAULT 0,
            records_duplicates INTEGER DEFAULT 0,
            records_drafts_created INTEGER DEFAULT 0,
            errors_json TEXT DEFAULT '[]',
            summary TEXT DEFAULT ''
        );
        """
    )
    conn.commit()
    conn.close()

    assert database.SCHEMA_VERSION == 2
    database.init_db()
    # Second init_db call must remain idempotent
    database.init_db()

    with database.get_conn() as db:
        run_cols = {r["name"] for r in db.execute("PRAGMA table_info(runs)").fetchall()}
        assert "checkpoint_json" in run_cols

        postman = db.execute(
            "SELECT enabled FROM job_sources WHERE source_type = 'lever' AND board_identifier = 'postman'"
        ).fetchone()
        assert postman is not None and postman["enabled"] == 0

        sprinto = db.execute(
            "SELECT enabled FROM job_sources WHERE source_type = 'lever' AND board_identifier = 'sprinto'"
        ).fetchone()
        assert sprinto is not None and sprinto["enabled"] == 0

        enabled_tokens = {
            (r["source_type"], r["board_identifier"])
            for r in db.execute("SELECT source_type, board_identifier FROM job_sources WHERE enabled = 1").fetchall()
        }
        assert ("sample", "hiring-bhaiya-demo") in enabled_tokens
        assert ("greenhouse", "razorpaysoftwareprivatelimited") in enabled_tokens
        assert ("greenhouse", "groww") in enabled_tokens
        assert ("greenhouse", "inmobi") in enabled_tokens
        assert ("lever", "cred") in enabled_tokens
        assert ("lever", "fampay") in enabled_tokens
        assert ("lever", "meesho") in enabled_tokens
        assert ("lever", "hevodata") in enabled_tokens
        assert ("lever", "porter") in enabled_tokens
        assert ("ashby", "sarvam") in enabled_tokens

        # Insert one stale 'running' run and one 'completed' run
        stages = json.dumps({"discover": "completed", "verify_dedup": "in_progress"})
        checkpoint = json.dumps({"completed_source_ids": [1, 2]})
        db.execute(
            """
            INSERT INTO runs(run_id, started_at, status, current_stage, stages_json, checkpoint_json)
            VALUES ('run-stale', '2026-01-01T00:00:00+00:00', 'running', 'verify_dedup', ?, ?)
            """,
            (stages, checkpoint),
        )
        db.execute(
            """
            INSERT INTO runs(run_id, started_at, ended_at, status, current_stage, stages_json, checkpoint_json)
            VALUES ('run-done', '2026-01-01T00:00:00+00:00', '2026-01-01T00:01:00+00:00', 'completed', 'done', '{}', '{}')
            """
        )

    recovered = database.recover_interrupted_runs()
    assert recovered == 1

    with database.get_conn() as db:
        stale_row = db.execute("SELECT * FROM runs WHERE run_id = 'run-stale'").fetchone()
        assert stale_row["status"] == "interrupted"
        assert stale_row["ended_at"] is not None
        assert stale_row["stages_json"] == stages
        assert stale_row["checkpoint_json"] == checkpoint

        done_row = db.execute("SELECT * FROM runs WHERE run_id = 'run-done'").fetchone()
        assert done_row["status"] == "completed"


def test_fetch_source_jobs_offline_mode_skips_live_cleanly(monkeypatch):
    monkeypatch.setattr(config.settings, "enable_live_discovery", False)

    live_jobs, live_err = fetch_source_jobs(
        {"name": "Razorpay", "source_type": "greenhouse", "board_identifier": "razorpaysoftwareprivatelimited"}
    )
    assert live_jobs == []
    assert live_err is None

    sample_jobs, sample_err = fetch_source_jobs(
        {"name": "Sample", "source_type": "sample", "board_identifier": "hiring-bhaiya-demo"}
    )
    assert len(sample_jobs) >= 5
    assert sample_err is None


def test_word_boundary_india_and_expanded_non_india_remote_exclusions():
    def _job(location: str, work_arrangement: str = "Unspecified") -> RawJob:
        return RawJob(
            employer_name="TestCo",
            title="Software Engineer",
            original_url="https://boards.greenhouse.io/testco/jobs/1",
            source_name="TestCo",
            source_type="greenhouse",
            location=location,
            work_arrangement=work_arrangement,
        )

    for non_india in (
        _job("Indianapolis, IN"),
        _job("Indianapolis, IN", "Remote"),
        _job("Indiana, USA"),
        _job("Indiana, USA", "Remote"),
        _job("Remote, US", "Remote"),
        _job("Remote - US", "Remote"),
        _job("Remote (US)", "Remote"),
        _job("Remote - EMEA", "Remote"),
        _job("Remote, EMEA", "Remote"),
        _job("United States", "Remote"),
        _job("North America", "Remote"),
    ):
        assert matches_filters(non_india, "Software and IT", [], config.DEFAULT_LOCATIONS) is False
        assert matches_filters(non_india, "Software and IT", [], ["Pan-India remote"]) is False

    assert matches_filters(_job("Remote - India", "Remote"), "Software and IT", [], config.DEFAULT_LOCATIONS) is True
    assert matches_filters(_job("Bengaluru"), "Software and IT", [], config.DEFAULT_LOCATIONS) is True


def test_rss_redirect_ssrf_guard(monkeypatch):
    monkeypatch.setattr(config.settings, "enable_live_discovery", True)
    requested_urls: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        requested_urls.append(url)
        if url == "https://public-jobs.example.org/redirect-loopback.rss":
            return httpx.Response(302, headers={"Location": "http://127.0.0.1/secret"})
        if url == "https://public-jobs.example.org/redirect-metadata.rss":
            return httpx.Response(302, headers={"Location": "https://169.254.169.254/latest/meta-data/"})
        if url == "https://public-jobs.example.org/redirect-safe.rss":
            return httpx.Response(302, headers={"Location": "https://cdn.example.org/jobs.rss"})
        if url == "https://cdn.example.org/jobs.rss":
            xml = (
                "<?xml version='1.0'?><rss version='2.0'><channel>"
                "<item><title>Python Intern</title><link>https://cdn.example.org/j/1</link>"
                "<location>India</location><description>Build Python APIs</description></item>"
                "</channel></rss>"
            )
            return httpx.Response(200, text=xml)
        return httpx.Response(404)

    real_client = httpx.Client

    def _mock_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(_handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr("app.services.discovery.httpx.Client", _mock_client)

    # 1. Direct private/loopback URL blocked before making any request
    jobs, err = fetch_source_jobs(
        {"name": "BadDirect", "source_type": "rss", "board_identifier": "http://127.0.0.1/feed.rss"}
    )
    assert jobs == []
    assert err is not None and "Blocked unsafe RSS" in err
    assert requested_urls == []

    # 2. Redirect to 127.0.0.1 blocked before hitting 127.0.0.1
    jobs, err = fetch_source_jobs(
        {
            "name": "BadRedirectLoopback",
            "source_type": "rss",
            "board_identifier": "https://public-jobs.example.org/redirect-loopback.rss",
        }
    )
    assert jobs == []
    assert err is not None and "Blocked unsafe RSS" in err
    assert requested_urls == ["https://public-jobs.example.org/redirect-loopback.rss"]

    # 3. Redirect to 169.254.169.254 blocked before hitting metadata IP
    requested_urls.clear()
    jobs, err = fetch_source_jobs(
        {
            "name": "BadRedirectMetadata",
            "source_type": "rss",
            "board_identifier": "https://public-jobs.example.org/redirect-metadata.rss",
        }
    )
    assert jobs == []
    assert err is not None and "Blocked unsafe RSS" in err
    assert requested_urls == ["https://public-jobs.example.org/redirect-metadata.rss"]

    # 4. Safe HTTPS redirect succeeds
    requested_urls.clear()
    jobs, err = fetch_source_jobs(
        {
            "name": "SafeRedirect",
            "source_type": "rss",
            "board_identifier": "https://public-jobs.example.org/redirect-safe.rss",
        }
    )
    assert err is None
    assert len(jobs) == 1
    assert jobs[0].location == "India"



def test_product_management_and_outside_india_filters():
    from app.services.discovery import RawJob, infer_category, infer_experience, matches_filters

    apm = RawJob(
        employer_name="Acme Global",
        title="Associate Product Manager (APM)",
        original_url="https://boards.greenhouse.io/acme/jobs/999",
        source_name="Acme",
        source_type="greenhouse",
        description="Work on product roadmap and analytics for global users.",
        location="Remote - US / EMEA",
        work_arrangement="Remote",
        experience_requirement=infer_experience("Associate Product Manager (APM)", "Work on product roadmap."),
    )
    cat = infer_category(apm.title, apm.description)
    assert cat == "Product management"
    assert apm.experience_requirement == "0-2 years / Fresher"
    assert matches_filters(apm, cat, ["Product management"], ["Pan-India remote"], "0-2 years") is False
    assert matches_filters(apm, cat, ["Product management"], ["Global / Outside India (Remote)"], "0-2 years") is True
    assert matches_filters(apm, cat, ["Product management"], ["Outside India (All Locations)"], "0-2 years") is True

    # Plain "Product Manager" (not Senior/Staff/Lead/5+ yrs) should NOT be filtered out under 0-2 years
    pm_exp = infer_experience("Product Manager - Payments", "Own discovery and specs.")
    sr_pm_exp = infer_experience("Senior Product Manager - Payments", "Own discovery and specs.")
    assert pm_exp == "Unspecified"
    assert sr_pm_exp == "Experienced (3+ years)"
