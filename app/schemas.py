"""Pydantic request/response schemas."""

from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field


class RunRequest(BaseModel):
    categories: list[str] = Field(default_factory=list)
    locations: list[str] = Field(default_factory=list)
    experience: str = "0-2 years"
    include_sample: bool = True
    verify_links: bool = False
    generate_drafts: bool = True
    max_drafts: int = Field(default=5, ge=0, le=25)


class DraftUpdateRequest(BaseModel):
    headline: Optional[str] = None
    caption: Optional[str] = None
    hashtags: Optional[str] = None
    cta: Optional[str] = None
    graphic_brief: Optional[str] = None
    approval_status: Optional[str] = None


class ManualPublishRequest(BaseModel):
    note: str = ""
    linkedin_post_urn: Optional[str] = None


class GenerateDraftRequest(BaseModel):
    post_type: str = "job_post"  # job_post | daily_roundup | internship_roundup | hiring_drive | career_tip | resume_guide
    job_id: Optional[int] = None
    topic: Optional[str] = None


class JobSourceCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    source_type: str = Field(..., pattern="^(greenhouse|lever|ashby|rss|sample)$")
    board_identifier: str = Field(..., min_length=1, max_length=300)
    employer_name: str = ""
    enabled: bool = True
    notes: str = ""


class JobSourceToggle(BaseModel):
    enabled: bool


class SettingsUpdateRequest(BaseModel):
    default_ai_provider: Optional[str] = None
    ai_daily_request_budget: Optional[int] = Field(default=None, ge=1, le=1000)
    gemini_model: Optional[str] = None
    openrouter_model: Optional[str] = None
    gemini_api_key: Optional[str] = None
    openrouter_api_key: Optional[str] = None
    enabled_categories: Optional[list[str]] = None
    enabled_locations: Optional[list[str]] = None
    experience_filter: Optional[str] = None
    brand_tagline: Optional[str] = None
    brand_voice: Optional[str] = None
    linkedin_enabled: Optional[bool] = None
    linkedin_organization_urn: Optional[str] = None


class AuthVerifyRequest(BaseModel):
    passcode: str = ""


class StateImportPayload(BaseModel):
    model_config = ConfigDict(extra="allow")

    schema_version: Optional[int] = None
    exported_at: Optional[str] = None
    job_sources: list[dict[str, Any]] = Field(default_factory=list)
    jobs: list[dict[str, Any]] = Field(default_factory=list)
    content_drafts: list[dict[str, Any]] = Field(default_factory=list)
    runs: list[dict[str, Any]] = Field(default_factory=list)
    app_settings: dict[str, Any] = Field(default_factory=dict)


class ApiMessage(BaseModel):
    ok: bool = True
    message: str
    data: dict[str, Any] = Field(default_factory=dict)
