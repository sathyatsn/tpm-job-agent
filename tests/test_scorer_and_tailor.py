from __future__ import annotations

import pytest

from tpm_agent.config import AppSettings, load_profile
from tpm_agent.matching import ApplicationTailor, JobScorer
from tpm_agent.models import JobPosting, SourceType


def _load_example_profile():
    return load_profile("config/profile.example.yaml")


def test_scorer_passes_strong_tpm_role() -> None:
    profile = _load_example_profile()
    scorer = JobScorer(profile=profile, min_score=65.0)
    job = JobPosting(
        external_id="gh-1",
        source=SourceType.GREENHOUSE,
        company="Databricks",
        title="Senior Technical Program Manager, AI Infrastructure",
        location="Remote (US)",
        url="https://example.com/jobs/1",
        description=(
            "Lead cross-functional execution across distributed systems, AWS, Kubernetes, "
            "CI/CD, observability, and OKRs & roadmapping for our AI / ML Platform."
        ),
        remote=True,
        salary_min=185000,
        salary_max=225000,
    )
    res = scorer.score(job)
    assert res.passed is True
    assert res.score >= 85.0
    assert "AWS" in res.matched_skills


def test_scorer_excludes_intern_or_sales_roles() -> None:
    profile = _load_example_profile()
    scorer = JobScorer(profile=profile, min_score=65.0)
    job = JobPosting(
        external_id="gh-2",
        source=SourceType.GREENHOUSE,
        company="Acme",
        title="Technical Program Manager Intern",
        location="Remote",
        url="https://example.com/jobs/2",
        description="Summer internship program.",
        remote=True,
    )
    res = scorer.score(job)
    assert res.passed is False
    assert res.score == 0.0
    assert any("Excluded" in rf for rf in res.red_flags)


@pytest.mark.asyncio
async def test_tailor_deterministic_fallback() -> None:
    profile = _load_example_profile()
    settings = AppSettings(llm_api_key="")
    scorer = JobScorer(profile=profile, min_score=65.0)
    tailor = ApplicationTailor(profile=profile, settings=settings)

    job = JobPosting(
        external_id="ash-1",
        source=SourceType.ASHBY,
        company="OpenAI",
        title="Staff Technical Program Manager, Inference Platform",
        location="San Francisco, CA",
        url="https://jobs.ashbyhq.com/openai/1",
        description="Own distributed systems and Kubernetes cloud infrastructure delivery.",
        remote=False,
    )
    match = scorer.score(job)
    materials = await tailor.tailor(job, match)
    assert materials.generated_by_llm is False
    assert "OpenAI" in materials.cover_letter
    assert "Staff Technical Program Manager" in materials.cover_letter
    assert len(materials.screening_answers) >= 1
