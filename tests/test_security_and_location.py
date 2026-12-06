from __future__ import annotations

import pytest

from tpm_agent.appliers import ApplierRouter
from tpm_agent.config import AppSettings, load_profile
from tpm_agent.matching import JobScorer
from tpm_agent.models import ApplicationStatus, JobPosting, SourceType, TailoredMaterials
from tpm_agent.security import is_safe_public_url, redact_secrets


def test_ssrf_and_url_validation() -> None:
    assert is_safe_public_url("https://boards.greenhouse.io/stripe/jobs/123") is True
    assert is_safe_public_url("http://127.0.0.1:8080/admin") is False
    assert is_safe_public_url("http://169.254.169.254/latest/meta-data/") is False
    assert is_safe_public_url("http://localhost/internal") is False
    assert is_safe_public_url("file:///etc/passwd") is False
    assert is_safe_public_url("http://10.0.0.5/secret") is False


def test_secret_redaction() -> None:
    leaked = "Error with Authorization: Bearer supersecret_token_1234567890 and re_abcdef1234567890123456"
    redacted = redact_secrets(leaked)
    assert "supersecret_token" not in redacted
    assert "re_abcdef1234567890123456" not in redacted
    assert "[REDACTED]" in redacted


def test_strict_bengaluru_location_gate() -> None:
    profile = load_profile("config/profile.yaml")
    scorer = JobScorer(profile=profile, min_score=65.0)

    blr_job = JobPosting(
        external_id="blr-1",
        source=SourceType.GREENHOUSE,
        company="Databricks",
        title="Senior Technical Program Manager, Cloud Infrastructure",
        location="Bengaluru, India",
        url="https://boards.greenhouse.io/databricks/jobs/1",
        description="Lead AWS, release management, distributed systems, Jira, and security & compliance.",
        remote=False,
    )
    us_job = JobPosting(
        external_id="us-1",
        source=SourceType.GREENHOUSE,
        company="Databricks",
        title="Senior Technical Program Manager, Cloud Infrastructure",
        location="San Francisco, CA, United States",
        url="https://boards.greenhouse.io/databricks/jobs/2",
        description="Lead AWS, release management, distributed systems, Jira, and security & compliance.",
        remote=False,
    )

    assert scorer.score(blr_job).passed is True
    us_res = scorer.score(us_job)
    assert us_res.passed is False
    assert us_res.score == 0.0
    assert any("strict locations" in rf for rf in us_res.red_flags)


@pytest.mark.asyncio
async def test_router_blocks_ssrf_url() -> None:
    profile = load_profile("config/profile.yaml")
    router = ApplierRouter(settings=AppSettings())
    bad_job = JobPosting(
        external_id="ssrf-1",
        source=SourceType.COMPANY_WEBSITE,
        company="EvilCorp",
        title="Technical Program Manager",
        location="Bengaluru",
        url="http://169.254.169.254/latest/meta-data/",
        apply_url="http://169.254.169.254/latest/meta-data/",
    )
    res = await router.apply(
        job=bad_job,
        profile=profile,
        materials=TailoredMaterials(cover_letter="test"),
        dry_run=True,
    )
    assert res.status == ApplicationStatus.FAILED
    assert res.blocker_type == "unsafe_url"


def test_experience_range_and_product_only_filters() -> None:
    from tpm_agent.matching.scorer import extract_required_experience_years

    assert extract_required_experience_years("5 - 8 years of experience managing cross-functional projects") == (5, 8)
    assert extract_required_experience_years("Minimum of 10+ years of technical program management experience") == (10, None)
    assert extract_required_experience_years("1-3 years of experience in project coordination") == (1, 3)

    profile = load_profile("config/profile.yaml")
    scorer = JobScorer(profile=profile, min_score=65.0)

    # 1. Valid 4-7 YOE Bengaluru product company role -> PASS
    good_job = JobPosting(
        external_id="yoe-ok",
        source=SourceType.GREENHOUSE,
        company="MongoDB",
        title="Technical Program Manager, Cloud",
        location="Bengaluru, India",
        url="https://boards.greenhouse.io/mongodb/jobs/1",
        description="5+ years of technical program management experience across AWS, release management, Jira, and distributed systems.",
    )
    assert scorer.score(good_job).passed is True

    # 2. Over-senior 10+ YOE role -> REJECT
    too_senior = JobPosting(
        external_id="yoe-high",
        source=SourceType.GREENHOUSE,
        company="MongoDB",
        title="Senior Technical Program Manager",
        location="Bengaluru, India",
        url="https://boards.greenhouse.io/mongodb/jobs/2",
        description="10+ years of experience leading large engineering organizations.",
    )
    res_high = scorer.score(too_senior)
    assert res_high.passed is False
    assert any("Requires 10+ yrs" in rf for rf in res_high.red_flags)

    # 3. Too-junior 1-3 YOE role -> REJECT
    too_junior = JobPosting(
        external_id="yoe-low",
        source=SourceType.GREENHOUSE,
        company="MongoDB",
        title="Technical Program Manager",
        location="Bengaluru, India",
        url="https://boards.greenhouse.io/mongodb/jobs/3",
        description="1-3 years of experience in project management.",
    )
    res_low = scorer.score(too_junior)
    assert res_low.passed is False
    assert any("Requires 1-3 yrs" in rf for rf in res_low.red_flags)

    # 4. IT services/consulting company -> REJECT (product_companies_only=True)
    consulting = JobPosting(
        external_id="svc-1",
        source=SourceType.LINKEDIN,
        company="Infosys",
        title="Technical Program Manager",
        location="Bengaluru, India",
        url="https://linkedin.com/jobs/view/999",
        description="5+ years of technical program management experience.",
    )
    res_svc = scorer.score(consulting)
    assert res_svc.passed is False
    assert any("non-product/consulting" in rf for rf in res_svc.red_flags)

    # 5. Current employer (Couchbase) -> REJECT
    current_emp = JobPosting(
        external_id="cb-1",
        source=SourceType.GREENHOUSE,
        company="Couchbase",
        title="Technical Program Manager II",
        location="Bengaluru, India",
        url="https://boards.greenhouse.io/couchbase/jobs/1",
        description="5+ years of technical program management experience.",
    )
    assert scorer.score(current_emp).passed is False


def test_imap_otp_reader_code_extraction() -> None:
    from tpm_agent.appliers.otp_reader import ImapOtpReader

    sample_email = (
        "Hi Sathya,\n\n"
        "Thank you for your interest in Okta. Please enter the following 8-character "
        "verification code to submit your application:\n\n"
        "81280332\n\n"
        "Thanks,\nOkta Recruiting"
    )
    assert ImapOtpReader.extract_code_from_text(sample_email) == "81280332"
