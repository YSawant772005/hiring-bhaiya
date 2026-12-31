"""Application configuration loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DEFAULT_CATEGORIES = [
    "Software and IT",
    "Product management",
    "Data analytics and AI/ML",
    "Marketing and digital marketing",
    "Finance and accounting",
    "Business development and sales",
    "Human resources",
    "Operations and management",
    "Design and content",
    "Internships and graduate programmes",
]

DEFAULT_LOCATIONS = [
    "Mumbai",
    "Pune",
    "Bengaluru",
    "Hyderabad",
    "Delhi NCR",
    "Other Indian cities",
    "Pan-India remote",
]

ALL_LOCATIONS = [
    *DEFAULT_LOCATIONS,
    "Global / Outside India (Remote)",
    "Outside India (All Locations)",
]


def _bool_env(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _int_env(*names: str, default: int) -> int:
    for name in names:
        raw = os.getenv(name)
        if raw is not None and raw.strip() != "":
            return int(raw.strip())
    return default


def _default_data_dir() -> Path:
    raw = (os.getenv("DATA_DIR") or "").strip()
    if not raw:
        return BASE_DIR / "data"
    p = Path(raw)
    if not p.is_absolute():
        p = BASE_DIR / p
    return p


def mask_secret(value: str | None) -> str:
    """Return a masked representation safe for API responses and logs."""
    if not value:
        return ""
    if len(value) <= 8:
        return "••••••••"
    return f"{value[:4]}••••{value[-4:]}"


@dataclass
class Settings:
    app_env: str = field(default_factory=lambda: os.getenv("APP_ENV", "development"))
    app_host: str = field(default_factory=lambda: os.getenv("APP_HOST", "127.0.0.1"))
    app_port: int = field(default_factory=lambda: _int_env("PORT", "APP_PORT", default=8000))
    data_dir: Path = field(default_factory=_default_data_dir)
    database_url: str = field(default_factory=lambda: os.getenv("DATABASE_URL", ""))
    secret_key: str = field(default_factory=lambda: os.getenv("SECRET_KEY", "local-dev-change-me"))

    automation_api_token: str = field(default_factory=lambda: os.getenv("AUTOMATION_API_TOKEN", ""))
    dashboard_passcode: str = field(default_factory=lambda: os.getenv("DASHBOARD_PASSCODE", ""))
    state_sync_gist_id: str = field(default_factory=lambda: os.getenv("STATE_SYNC_GIST_ID", ""))
    state_sync_github_token: str = field(default_factory=lambda: os.getenv("STATE_SYNC_GITHUB_TOKEN", ""))

    default_ai_provider: str = field(default_factory=lambda: os.getenv("DEFAULT_AI_PROVIDER", "template"))
    ai_daily_request_budget: int = field(default_factory=lambda: int(os.getenv("AI_DAILY_REQUEST_BUDGET", "30")))

    gemini_api_key: str = field(default_factory=lambda: os.getenv("GEMINI_API_KEY", ""))
    gemini_model: str = field(default_factory=lambda: os.getenv("GEMINI_MODEL", "gemini-2.0-flash"))

    openrouter_api_key: str = field(default_factory=lambda: os.getenv("OPENROUTER_API_KEY", ""))
    openrouter_model: str = field(
        default_factory=lambda: os.getenv("OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct:free")
    )

    job_http_timeout_seconds: int = field(default_factory=lambda: int(os.getenv("JOB_HTTP_TIMEOUT_SECONDS", "12")))
    job_verify_links: bool = field(default_factory=lambda: _bool_env("JOB_VERIFY_LINKS", True))
    enable_live_discovery: bool = field(default_factory=lambda: _bool_env("ENABLE_LIVE_DISCOVERY", True))

    linkedin_enabled: bool = field(default_factory=lambda: _bool_env("LINKEDIN_ENABLED", False))
    linkedin_client_id: str = field(default_factory=lambda: os.getenv("LINKEDIN_CLIENT_ID", ""))
    linkedin_client_secret: str = field(default_factory=lambda: os.getenv("LINKEDIN_CLIENT_SECRET", ""))
    linkedin_redirect_uri: str = field(
        default_factory=lambda: os.getenv("LINKEDIN_REDIRECT_URI", "http://127.0.0.1:8000/api/linkedin/callback")
    )
    linkedin_organization_urn: str = field(default_factory=lambda: os.getenv("LINKEDIN_ORGANIZATION_URN", ""))

    @property
    def sqlite_path(self) -> Path:
        prefix = "sqlite:///"
        if self.database_url.startswith(prefix):
            raw = self.database_url[len(prefix):]
            p = Path(raw)
            if not p.is_absolute():
                p = BASE_DIR / p
            return p
        return Path(self.data_dir) / "hiring_bhaiya.db"


settings = Settings()
