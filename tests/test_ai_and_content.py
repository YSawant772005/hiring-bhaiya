"""Tests for AI budget/quota fallback and Hiring Bhaiya content generation."""

from app import config, database
from app.services import ai_providers
from app.services.content import generate_roundup_draft


def test_ai_template_fallback_works_without_keys(tmp_path, monkeypatch):
    test_db = tmp_path / "ai_test.db"
    monkeypatch.setattr(config.settings, "database_url", f"sqlite:///{test_db.as_posix()}")
    monkeypatch.setattr(config.settings, "gemini_api_key", "")
    monkeypatch.setattr(config.settings, "openrouter_api_key", "")
    database.init_db()

    res = ai_providers.generate_text("Write a post", fallback_text="Safe template post")
    assert res.provider == "template"
    assert res.text == "Safe template post"


def test_career_tip_and_resume_guide_drafts():
    tip = generate_roundup_draft([], post_type="career_tip")
    assert tip["post_type"] == "career_tip"
    assert "#HiringBhaiya" in tip["hashtags"]

    resume = generate_roundup_draft([], post_type="resume_guide")
    assert resume["post_type"] == "resume_guide"
    assert "resume" in resume["headline"].lower()
