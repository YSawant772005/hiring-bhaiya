"""Tests for URL normalisation, deduplication, and verification rules."""

from app.services.verification import (
    build_dedup_key,
    classify_verification,
    has_expired_evidence,
    is_publish_eligible,
    normalize_url,
)


def test_normalize_url_strips_tracking_params():
    u1 = "https://www.boards.greenhouse.io/company/jobs/123/?utm_source=linkedin&gh_src=abc#top"
    u2 = "https://boards.greenhouse.io/company/jobs/123"
    assert normalize_url(u1) == normalize_url(u2)


def test_dedup_key_matches_equivalent_jobs():
    k1 = build_dedup_key("Acme India", "Software Engineer Intern", "Bengaluru")
    k2 = build_dedup_key("acme  india!", "Software Engineer Intern", "bengaluru ")
    assert k1 == k2


def test_expired_evidence_detected():
    assert has_expired_evidence("Sorry, this position is no longer accepting applications.") is True
    assert has_expired_evidence("We are hiring a Python developer.") is False


def test_classify_confirmed_ats_job():
    vstatus, lstatus, _ = classify_verification(
        source_type="greenhouse",
        original_url="https://boards.greenhouse.io/acme/jobs/12345",
        employer_name="Acme",
        title="Software Engineer Intern",
        description="Build Python APIs and learn distributed systems in a supportive team.",
        link_status="ok",
    )
    assert vstatus == "confirmed"
    assert lstatus == "active"


def test_classify_dead_link_as_uncertain_expired():
    vstatus, lstatus, _ = classify_verification(
        source_type="greenhouse",
        original_url="https://boards.greenhouse.io/acme/jobs/12345",
        employer_name="Acme",
        title="Software Engineer Intern",
        description="Valid description of role that was actually closed.",
        link_status="dead",
    )
    assert vstatus == "uncertain"
    assert lstatus == "expired"


def test_classify_sample_as_partially_verified():
    vstatus, lstatus, _ = classify_verification(
        source_type="sample",
        original_url="https://example.com/careers/demo",
        employer_name="DemoCloud",
        title="Backend Intern",
        description="Demo record.",
        link_status="unchecked",
    )
    assert vstatus == "partially_verified"
    assert lstatus == "active"


def test_classify_official_ats_custom_employer_domains():
    long_desc = "Build reliable backend microservices in Python and Go for India fintech scale."

    # Custom employer career HTTPS domain with verified HTTP link -> confirmed
    vstatus, lstatus, _ = classify_verification(
        source_type="greenhouse",
        original_url="https://razorpay.com/jobs/?gh_jid=999",
        employer_name="Razorpay",
        title="Backend Engineer",
        description=long_desc,
        link_status="ok",
    )
    assert vstatus == "confirmed"
    assert lstatus == "active"

    # Custom employer career HTTPS domain with unchecked link -> partially_verified
    vstatus2, lstatus2, _ = classify_verification(
        source_type="ashby",
        original_url="https://careers.sarvam.ai/roles/abc",
        employer_name="Sarvam AI",
        title="ML Engineer",
        description=long_desc,
        link_status="unchecked",
    )
    assert vstatus2 == "partially_verified"
    assert lstatus2 == "active"

    # Lever custom career domain with error or non-HTTPS -> uncertain
    vstatus_err, lstatus_err, _ = classify_verification(
        source_type="lever",
        original_url="https://careers.cred.club/jobs/1",
        employer_name="CRED",
        title="SDE-1",
        description=long_desc,
        link_status="error",
    )
    assert vstatus_err == "uncertain"
    assert lstatus_err == "uncertain"

    vstatus_http, lstatus_http, _ = classify_verification(
        source_type="greenhouse",
        original_url="http://careers.example.in/jobs/1",
        employer_name="Example",
        title="SDE-1",
        description=long_desc,
        link_status="ok",
    )
    assert vstatus_http == "uncertain"
    assert lstatus_http == "uncertain"

    # Short description (< 40 chars) remains blocked
    vstatus_short, lstatus_short, _ = classify_verification(
        source_type="greenhouse",
        original_url="https://boards.greenhouse.io/acme/jobs/1",
        employer_name="Acme",
        title="SDE-1",
        description="Too short.",
        link_status="ok",
    )
    assert vstatus_short == "uncertain"
    assert lstatus_short == "uncertain"


def test_is_publish_eligible_gate():
    assert is_publish_eligible("confirmed", "active") is True
    assert is_publish_eligible("partially_verified", "active") is True
    assert is_publish_eligible("uncertain", "active") is False
    assert is_publish_eligible("confirmed", "expired") is False
    assert is_publish_eligible("partially_verified", "uncertain") is False
    assert is_publish_eligible("uncertain", "expired") is False
