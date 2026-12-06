from __future__ import annotations

from pathlib import Path

import httpx
import pytest
import respx

from tpm_agent.appliers import ApplierRouter
from tpm_agent.appliers.base import JobApplier
from tpm_agent.config import AppSettings, CandidateProfile, TargetsConfig, load_profile
from tpm_agent.models import (
    ApplicationStatus,
    ApplyResult,
    JobPosting,
    SourceType,
    TailoredMaterials,
)
from tpm_agent.orchestrator import OvernightOrchestrator
from tpm_agent.reporting import MorningNotifier, ReportRenderer
from tpm_agent.sources.base import JobSource
from tpm_agent.storage import Storage


class FakeSource(JobSource):
    name = "fake_source"

    def __init__(self, jobs: list[JobPosting]) -> None:
        self._jobs = jobs

    async def fetch_jobs(self, queries: list[str]) -> list[JobPosting]:
        return list(self._jobs)


class FakeApplier(JobApplier):
    name = "fake_applier"

    async def apply(
        self,
        job: JobPosting,
        profile: CandidateProfile,
        materials: TailoredMaterials,
        dry_run: bool = True,
    ) -> ApplyResult:
        if "captcha" in job.company.lower():
            return ApplyResult(
                status=ApplicationStatus.SKIPPED_BOT_BLOCKED,
                message="Negated: CAPTCHA/bot gate detected; automatically skipped.",
                applier_name=self.name,
                blocker_type="bot_blocked",
            )
        if dry_run:
            return ApplyResult(
                status=ApplicationStatus.DRY_RUN,
                message="Simulated dry run",
                applier_name=self.name,
            )
        return ApplyResult(
            status=ApplicationStatus.SUBMITTED,
            message="Submitted cleanly",
            applier_name=self.name,
        )


@pytest.mark.asyncio
@respx.mock
async def test_overnight_orchestrator_end_to_end_and_notifications(tmp_path: Path) -> None:
    profile = load_profile("config/profile.example.yaml")
    targets = TargetsConfig()
    settings = AppSettings(
        tpm_agent_dry_run=False,
        tpm_agent_db_path=str(tmp_path / "agent.db"),
        tpm_agent_report_dir=str(tmp_path / "reports"),
        slack_webhook_url="https://hooks.slack.com/services/TEST/TEST/TEST",
        discord_webhook_url="https://discord.com/api/webhooks/TEST/TEST",
    )

    respx.post("https://hooks.slack.com/services/TEST/TEST/TEST").mock(
        return_value=httpx.Response(200, text="ok")
    )
    respx.post("https://discord.com/api/webhooks/TEST/TEST").mock(
        return_value=httpx.Response(204)
    )

    jobs = [
        JobPosting(
            external_id="2",
            source=SourceType.LINKEDIN,
            company="CaptchaCorp",
            title="Senior Technical Program Manager, AI Platform",
            location="Remote",
            url="https://linkedin.com/jobs/view/2",
            description="Lead AWS, Kubernetes, distributed systems, CI/CD, Python, observability, and OKRs.",
            remote=True,
        ),
        JobPosting(
            external_id="1",
            source=SourceType.GREENHOUSE,
            company="Stripe",
            title="Senior Technical Program Manager, Cloud Infrastructure",
            location="Remote",
            url="https://boards.greenhouse.io/stripe/jobs/1",
            description="Lead AWS, Kubernetes, distributed systems, CI/CD, and OKRs.",
            remote=True,
        ),
        JobPosting(
            external_id="3",
            source=SourceType.COMPANY_WEBSITE,
            company="ExampleCo",
            title="Technical Program Manager Intern",
            location="Remote",
            url="https://example.com/jobs/3",
            description="Internship role.",
            remote=True,
        ),
    ]

    fake_applier = FakeApplier()
    router = ApplierRouter(
        settings=settings,
        ats_applier=fake_applier,
        portal_applier=fake_applier,
    )
    orchestrator = OvernightOrchestrator(
        profile=profile,
        targets=targets,
        settings=settings,
        storage=Storage(tmp_path / "agent.db"),
        sources=[FakeSource(jobs)],
        router=router,
        renderer=ReportRenderer(tmp_path / "reports"),
        notifier=MorningNotifier(settings=settings),
        apply_delay_override=(0, 0),
        max_apps_override=1,
    )

    summary, html_path, md_path, notify_results = await orchestrator.run_overnight(
        dry_run=False, send_report=True
    )

    assert summary.total_discovered == 3
    assert summary.total_qualified == 2
    assert summary.submitted_count == 1
    assert summary.manual_review_count == 0
    assert summary.skipped_count == 2  # 1 low score + 1 negated bot_blocked (did not block Stripe!)
    assert html_path.exists()
    assert md_path.exists()
    assert "Stripe" in html_path.read_text(encoding="utf-8")
    assert "CaptchaCorp" in md_path.read_text(encoding="utf-8")
    assert notify_results == {"slack": "sent", "discord": "sent"}

    # Second run with same jobs should deduplicate all of them
    summary2, _, _, _ = await orchestrator.run_overnight(dry_run=False, send_report=False)
    assert summary2.total_discovered == 3
    assert summary2.total_new == 0
    assert summary2.submitted_count == 0
