"""SQLite database setup, schema migrations, and helper functions.

Uses standard sqlite3 with WAL mode for simplicity and zero external setup.
All queries use standard SQL compatible with a future PostgreSQL migration.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from app.config import DEFAULT_CATEGORIES, DEFAULT_LOCATIONS, settings

SCHEMA_VERSION = 2

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS job_sources (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    source_type TEXT NOT NULL,        -- greenhouse | lever | ashby | rss | sample
    board_identifier TEXT NOT NULL,   -- board token / RSS URL / 'sample'
    employer_name TEXT,
    enabled INTEGER NOT NULL DEFAULT 1,
    notes TEXT DEFAULT '',
    last_fetched_at TEXT,
    last_status TEXT DEFAULT 'never',
    created_at TEXT NOT NULL,
    UNIQUE(source_type, board_identifier)
);

CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employer_name TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT DEFAULT '',
    category TEXT DEFAULT 'Internships and graduate programmes',
    location TEXT DEFAULT 'India',
    work_arrangement TEXT DEFAULT 'Unspecified',
    experience_requirement TEXT DEFAULT 'Unspecified',
    employment_type TEXT DEFAULT 'Unspecified',
    salary TEXT,
    eligibility_criteria TEXT,
    application_deadline TEXT,
    original_url TEXT NOT NULL,
    normalized_url TEXT NOT NULL,
    source_name TEXT NOT NULL,
    source_type TEXT NOT NULL,
    source_job_id TEXT DEFAULT '',
    dedup_key TEXT NOT NULL,
    is_duplicate INTEGER NOT NULL DEFAULT 0,
    duplicate_of_id INTEGER,
    verification_status TEXT NOT NULL DEFAULT 'uncertain', -- confirmed | partially_verified | uncertain
    verification_notes TEXT DEFAULT '',
    link_status TEXT DEFAULT 'unchecked',                  -- ok | dead | error | unchecked
    listing_status TEXT NOT NULL DEFAULT 'active',         -- active | expired | uncertain
    discovered_at TEXT NOT NULL,
    last_checked_at TEXT NOT NULL,
    run_id TEXT
);

CREATE INDEX IF NOT EXISTS idx_jobs_normalized_url ON jobs(normalized_url);
CREATE INDEX IF NOT EXISTS idx_jobs_dedup_key ON jobs(dedup_key);
CREATE INDEX IF NOT EXISTS idx_jobs_verification ON jobs(verification_status);
CREATE INDEX IF NOT EXISTS idx_jobs_listing_status ON jobs(listing_status);

CREATE TABLE IF NOT EXISTS content_drafts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id INTEGER,
    post_type TEXT NOT NULL,         -- job_post | daily_roundup | internship_roundup | hiring_drive | career_tip | resume_guide
    headline TEXT NOT NULL,
    caption TEXT NOT NULL,
    hashtags TEXT DEFAULT '',
    cta TEXT DEFAULT '',
    source_attribution TEXT DEFAULT '',
    graphic_brief TEXT DEFAULT '',
    graphic_path TEXT DEFAULT '',
    original_url TEXT DEFAULT '',
    verification_status TEXT DEFAULT 'uncertain',
    source_name TEXT DEFAULT '',
    ai_provider TEXT DEFAULT 'template',
    ai_model TEXT DEFAULT '',
    approval_status TEXT NOT NULL DEFAULT 'draft',  -- draft | pending_review | approved | rejected
    publish_status TEXT NOT NULL DEFAULT 'not_published', -- not_published | manual_published | api_published | failed
    linkedin_post_urn TEXT,
    idempotency_key TEXT UNIQUE,
    published_at TEXT,
    manual_published_note TEXT DEFAULT '',
    impressions INTEGER DEFAULT 0,
    likes INTEGER DEFAULT 0,
    comments INTEGER DEFAULT 0,
    shares INTEGER DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY (job_id) REFERENCES jobs(id) ON DELETE SET NULL
);

CREATE INDEX IF NOT EXISTS idx_drafts_approval ON content_drafts(approval_status);
CREATE INDEX IF NOT EXISTS idx_drafts_publish ON content_drafts(publish_status);

CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    status TEXT NOT NULL,              -- running | completed | partial | failed | interrupted
    current_stage TEXT NOT NULL,
    filters_json TEXT DEFAULT '{}',
    stages_json TEXT DEFAULT '{}',
    checkpoint_json TEXT DEFAULT '{}',
    records_discovered INTEGER DEFAULT 0,
    records_verified INTEGER DEFAULT 0,
    records_duplicates INTEGER DEFAULT 0,
    records_drafts_created INTEGER DEFAULT 0,
    errors_json TEXT DEFAULT '[]',
    summary TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS ai_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    usage_date TEXT NOT NULL,          -- YYYY-MM-DD
    requests_count INTEGER DEFAULT 0,
    estimated_tokens INTEGER DEFAULT 0,
    exact_tokens INTEGER,
    quota_exhausted INTEGER DEFAULT 0,
    last_error TEXT DEFAULT '',
    updated_at TEXT NOT NULL,
    UNIQUE(provider, model, usage_date)
);

CREATE TABLE IF NOT EXISTS linkedin_tokens (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    access_token TEXT,
    expires_at TEXT,
    organization_urn TEXT,
    scopes TEXT DEFAULT '',
    connected_at TEXT,
    updated_at TEXT NOT NULL
);
"""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_db_path() -> Path:
    db_path = settings.sqlite_path
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return db_path


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    conn = sqlite3.connect(str(get_db_path()), timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Create tables, run idempotent migrations, and seed safe default settings & starter sources."""
    now = utc_now_iso()
    with get_conn() as conn:
        conn.executescript(SCHEMA_SQL)

        prev_row = conn.execute(
            "SELECT value FROM schema_meta WHERE key = 'schema_version'"
        ).fetchone()
        prev_version = prev_row["value"] if prev_row else None

        # Idempotent migration: ensure runs.checkpoint_json exists on older databases
        run_cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(runs)").fetchall()
        }
        if "checkpoint_json" not in run_cols:
            conn.execute("ALTER TABLE runs ADD COLUMN checkpoint_json TEXT DEFAULT '{}'")

        conn.execute(
            "INSERT OR REPLACE INTO schema_meta(key, value) VALUES ('schema_version', ?)",
            (str(SCHEMA_VERSION),),
        )

        # Default app settings
        defaults = {
            "brand_name": "Hiring Bhaiya",
            "brand_tagline": "Jobs. Internships. Opportunities. Your career starts here.",
            "brand_voice": "Friendly, clear, energetic, helpful to young professionals, professional without sounding corporate. No fake urgency or exaggerated claims.",
            "enabled_categories": DEFAULT_CATEGORIES,
            "enabled_locations": DEFAULT_LOCATIONS,
            "experience_filter": "0-2 years",
            "default_ai_provider": settings.default_ai_provider,
            "ai_daily_request_budget": settings.ai_daily_request_budget,
            "gemini_model": settings.gemini_model,
            "openrouter_model": settings.openrouter_model,
            "gemini_api_key_override": "",
            "openrouter_api_key_override": "",
            "linkedin_enabled": settings.linkedin_enabled,
            "linkedin_organization_urn": settings.linkedin_organization_urn,
        }
        for key, value in defaults.items():
            conn.execute(
                "INSERT OR IGNORE INTO app_settings(key, value_json, updated_at) VALUES (?, ?, ?)",
                (key, json.dumps(value), now),
            )

        # Disable known dead/migrated Lever boards if present from an earlier seed
        if prev_version in {"1", "2"}:
            conn.execute(
                """
                UPDATE job_sources
                SET enabled = 0,
                    notes = 'Deprecated: Lever public board moved or returned HTTP 404.'
                WHERE source_type = 'lever'
                  AND board_identifier IN ('postman', 'sprinto')
                  AND enabled = 1
                """
            )
        # One-time migration from v1: enable upgraded Greenhouse starter seeds
        if prev_version == "1":
            conn.execute(
                """
                UPDATE job_sources
                SET enabled = 1
                WHERE source_type = 'greenhouse'
                  AND board_identifier IN ('gitlab', 'razorpaysoftwareprivatelimited', 'inmobi')
                """
            )

        # Seed modular sources (offline demo + India-friendly public ATS boards & permitted RSS feeds)
        seed_sources = [
            (
                "Sample Verified Feed (Offline Demo)",
                "sample",
                "hiring-bhaiya-demo",
                "Multiple Employers",
                1,
                "Built-in demo records for beginner testing with no internet or API keys needed.",
            ),
            (
                "Razorpay (Greenhouse)",
                "greenhouse",
                "razorpaysoftwareprivatelimited",
                "Razorpay",
                1,
                "India fintech employer Greenhouse public board (Bengaluru, Mumbai, Gurugram).",
            ),
            (
                "Groww (Greenhouse)",
                "greenhouse",
                "groww",
                "Groww",
                1,
                "India investment platform Greenhouse public board (Bengaluru).",
            ),
            (
                "AlphaSense India (Greenhouse)",
                "greenhouse",
                "alphasenseindia",
                "AlphaSense",
                1,
                "AlphaSense India Greenhouse public board (Bengaluru, Pune, Mumbai, Delhi, Remote-India).",
            ),
            (
                "SonicWall (Greenhouse)",
                "greenhouse",
                "sonicwall",
                "SonicWall",
                1,
                "SonicWall Greenhouse public board (Bengaluru, Pune).",
            ),
            (
                "GitLab (Greenhouse)",
                "greenhouse",
                "gitlab",
                "GitLab",
                1,
                "Official Greenhouse public job-board API endpoint (India / Remote).",
            ),
            (
                "InMobi (Greenhouse)",
                "greenhouse",
                "inmobi",
                "InMobi",
                1,
                "India adtech/mobile employer Greenhouse public board (verified live HTTP 200).",
            ),
            (
                "CRED (Lever)",
                "lever",
                "cred",
                "CRED",
                1,
                "India fintech employer Lever public postings API (Bengaluru).",
            ),
            (
                "FamPay (Lever)",
                "lever",
                "fampay",
                "FamPay",
                1,
                "India fintech employer Lever public postings API (Bengaluru).",
            ),
            (
                "Meesho (Lever)",
                "lever",
                "meesho",
                "Meesho",
                1,
                "India e-commerce employer Lever public postings API (Bengaluru).",
            ),
            (
                "Hevo Data (Lever)",
                "lever",
                "hevodata",
                "Hevo Data",
                1,
                "India data platform employer Lever public postings API (Bengaluru / Remote).",
            ),
            (
                "Porter (Lever)",
                "lever",
                "porter",
                "Porter",
                1,
                "India logistics tech employer Lever public postings API (Bengaluru).",
            ),
            (
                "Sarvam AI (Ashby)",
                "ashby",
                "sarvam",
                "Sarvam AI",
                1,
                "India AI employer Ashby public job board API (Bengaluru, Mumbai, Delhi, Chennai).",
            ),
            (
                "CertifyOS (Ashby)",
                "ashby",
                "certifyos",
                "CertifyOS",
                1,
                "Ashby public job board API (Bengaluru, Pune, Mumbai, New Delhi).",
            ),
            (
                "AiPrise (Ashby)",
                "ashby",
                "aiprise",
                "AiPrise",
                1,
                "Ashby public job board API (Bengaluru).",
            ),
            (
                "Smallest.ai (Ashby)",
                "ashby",
                "smallest",
                "Smallest.ai",
                1,
                "India voice AI employer Ashby public job board API (Bengaluru, Mumbai).",
            ),
            (
                "Linear (Ashby)",
                "ashby",
                "linear",
                "Linear",
                0,
                "Example global remote Ashby public job board API (toggle ON to query live).",
            ),
            (
                "We Work Remotely — Programming RSS",
                "rss",
                "https://weworkremotely.com/categories/remote-programming-jobs.rss",
                "We Work Remotely",
                0,
                "Permitted public RSS feed (toggle ON to include global/Pan-India remote listings).",
            ),
            (
                "Remote OK — Public Job Feed RSS",
                "rss",
                "https://remoteok.com/remote-jobs.rss",
                "Remote OK",
                0,
                "Permitted public RSS feed with attribution/linkback preserved (toggle ON to query live).",
            ),
        ]
        for name, stype, bid, emp, enabled, notes in seed_sources:
            conn.execute(
                """
                INSERT OR IGNORE INTO job_sources
                (name, source_type, board_identifier, employer_name, enabled, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (name, stype, bid, emp, enabled, notes, now),
            )


def recover_interrupted_runs() -> int:
    """Transition any stale 'running' runs left by a killed/crashed process to 'interrupted'."""
    now = utc_now_iso()
    with get_conn() as conn:
        cur = conn.execute(
            """
            UPDATE runs
            SET status = 'interrupted',
                ended_at = ?
            WHERE status = 'running'
            """,
            (now,),
        )
        return int(cur.rowcount or 0)


def get_setting(key: str, default=None):
    with get_conn() as conn:
        row = conn.execute("SELECT value_json FROM app_settings WHERE key = ?", (key,)).fetchone()
        if not row:
            return default
        return json.loads(row["value_json"])


def set_setting(key: str, value) -> None:
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO app_settings(key, value_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
            """,
            (key, json.dumps(value), utc_now_iso()),
        )
