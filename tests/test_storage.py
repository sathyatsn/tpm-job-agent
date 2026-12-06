from __future__ import annotations

from pathlib import Path

from tpm_agent.models import (
    ApplicationRecord,
    ApplicationStatus,
    JobPosting,
    MatchResult,
    RunSummary,
    SourceType,
    utc_now,
)
from tpm_agent.storage import Storage


def _sample_job(company: str = "Stripe", ext_id: str = "101") -> JobPosting:
    return JobPosting(
        external_id=ext_id,
        source=SourceType.GREENHOUSE,
        company=company,
        title="Senior Technical Program Manager, Cloud Infrastructure",
        location="Remote - US",
        url=f"https://boards.greenhouse.io/stripe/jobs/{ext_id}",
        apply_url=f"https://boards.greenhouse.io/stripe/jobs/{ext_id}",
        description="Lead distributed systems and AWS cloud infrastructure programs.",
        remote=True,
    )


def test_storage_dedup_cooldown_and_summary(tmp_path: Path) -> None:
    db_path = tmp_path / "test.db"
    storage = Storage(db_path)

    run_id = "20261129_010000"
    summary = RunSummary(
        run_id=run_id,
        started_at=utc_now(),
        dry_run=False,
        total_discovered=2,
        total_new=2,
        total_qualified=1,
        submitted_count=1,
    )
    storage.save_run(summary)

    job = _sample_job()
    assert not storage.has_seen_fingerprint(job.fingerprint)
    assert not storage.applied_to_company_recently("Stripe", days=30)

    record = ApplicationRecord(
        run_id=run_id,
        fingerprint=job.fingerprint,
        job=job,
        match=MatchResult(score=88.5, passed=True, reasons=["Strong title match"]),
        status=ApplicationStatus.SUBMITTED,
        message="Submitted",
        cover_letter="Dear Stripe Hiring Team...",
    )
    storage.save_application(record)

    assert storage.has_seen_fingerprint(job.fingerprint)
    assert storage.applied_to_company_recently("stripe", days=30)

    loaded = storage.get_run_summary(run_id)
    assert loaded is not None
    assert loaded.run_id == run_id
    assert len(loaded.records) == 1
    assert loaded.records[0].job.company == "Stripe"
    assert loaded.records[0].status == ApplicationStatus.SUBMITTED

    stats = storage.get_stats()
    assert stats["total_runs"] == 1
    assert stats["submitted"] == 1
