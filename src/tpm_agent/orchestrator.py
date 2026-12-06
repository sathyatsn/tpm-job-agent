from __future__ import annotations

import asyncio
import random
from datetime import datetime, timezone
from pathlib import Path

from tpm_agent.appliers import ApplierRouter
from tpm_agent.config import AppSettings, CandidateProfile, TargetsConfig
from tpm_agent.matching import ApplicationTailor, JobScorer
from tpm_agent.models import (
    ApplicationRecord,
    ApplicationStatus,
    JobPosting,
    RunSummary,
    utc_now,
)
from tpm_agent.reporting import MorningNotifier, ReportRenderer
from tpm_agent.sources import (
    AggregatorsSource,
    AshbySource,
    CompanyCareerWebsiteSource,
    GreenhouseSource,
    JobSource,
    LeverSource,
    MajorPortalsSource,
)
from tpm_agent.security import redact_secrets
from tpm_agent.storage import Storage


class OvernightOrchestrator:
    """Coordinates overnight job discovery, TPM scoring, tailoring, applying, and morning reporting."""

    def __init__(
        self,
        profile: CandidateProfile,
        targets: TargetsConfig,
        settings: AppSettings,
        storage: Storage | None = None,
        sources: list[JobSource] | None = None,
        router: ApplierRouter | None = None,
        tailor: ApplicationTailor | None = None,
        renderer: ReportRenderer | None = None,
        notifier: MorningNotifier | None = None,
        include_portals: bool = True,
        apply_delay_override: tuple[int, int] | None = None,
        max_apps_override: int | None = None,
    ) -> None:
        self.profile = profile
        self.targets = targets
        self.settings = settings
        self.storage = storage or Storage(settings.tpm_agent_db_path)
        self.min_score = (
            settings.tpm_agent_min_match_score
            if settings.tpm_agent_min_match_score is not None
            else targets.guardrails.min_match_score
        )
        if max_apps_override is not None:
            self.max_apps = max_apps_override
        elif settings.tpm_agent_max_applications_per_night is not None:
            self.max_apps = settings.tpm_agent_max_applications_per_night
        else:
            self.max_apps = targets.guardrails.max_applications_per_night
        self.scorer = JobScorer(profile=profile, min_score=self.min_score)
        self.tailor = tailor or ApplicationTailor(profile=profile, settings=settings)
        self.router = router or ApplierRouter(settings=settings)
        self.renderer = renderer or ReportRenderer(report_dir=settings.tpm_agent_report_dir)
        self.notifier = notifier or MorningNotifier(settings=settings)
        self.apply_delay = apply_delay_override or targets.guardrails.delay_between_applications_seconds
        self.sources = sources if sources is not None else self._build_default_sources(include_portals)

    def _build_default_sources(self, include_portals: bool) -> list[JobSource]:
        sources: list[JobSource] = [
            GreenhouseSource(self.targets.greenhouse_boards),
            LeverSource(self.targets.lever_boards),
            AshbySource(self.targets.ashby_boards),
            CompanyCareerWebsiteSource(self.targets.company_websites),
            AggregatorsSource(self.targets.aggregators, self.settings),
        ]
        if include_portals:
            sources.append(MajorPortalsSource(self.targets.portals, self.settings))
        return sources

    async def run_overnight(
        self,
        dry_run: bool | None = None,
        send_report: bool = False,
    ) -> tuple[RunSummary, Path, Path, dict[str, str]]:
        effective_dry_run = self.settings.tpm_agent_dry_run if dry_run is None else dry_run
        started = utc_now()
        run_id = started.strftime("%Y%m%d_%H%M%S")
        summary = RunSummary(run_id=run_id, started_at=started, dry_run=effective_dry_run)
        self.storage.save_run(summary)

        # 1. Discover jobs from all configured sources
        discovered: list[JobPosting] = []
        for source in self.sources:
            try:
                found = await source.fetch_jobs(self.targets.search_queries)
                discovered.extend(found)
                if isinstance(source, MajorPortalsSource) and source.last_warnings:
                    for k, v in source.last_warnings.items():
                        summary.source_errors[f"{source.name}:{k}"] = redact_secrets(v)
            except Exception as exc:
                summary.source_errors[source.name] = redact_secrets(str(exc))

        summary.total_discovered = len(discovered)

        # 2. Deduplicate within run + against historical SQLite database
        new_jobs: list[JobPosting] = []
        seen_in_run: set[str] = set()
        for job in discovered:
            fp = job.fingerprint
            if fp in seen_in_run or self.storage.has_seen_fingerprint(fp):
                continue
            seen_in_run.add(fp)
            new_jobs.append(job)

        summary.total_new = len(new_jobs)

        # 3. Score all new jobs and sort highest fit first
        scored_pairs = [(job, self.scorer.score(job)) for job in new_jobs]
        scored_pairs.sort(key=lambda pair: pair[1].score, reverse=True)

        applied_or_attempted = 0
        cooldown_days = self.targets.guardrails.never_reapply_same_company_days

        for job, match in scored_pairs:
            if not match.passed:
                record = ApplicationRecord(
                    run_id=run_id,
                    fingerprint=job.fingerprint,
                    job=job,
                    match=match,
                    status=ApplicationStatus.SKIPPED_LOW_SCORE,
                    message=f"Score {match.score}% below threshold {self.min_score}%",
                )
                summary.skipped_count += 1
                self.storage.save_application(record)
                summary.records.append(record)
                continue

            summary.total_qualified += 1

            # Check company cooldown
            if self.storage.applied_to_company_recently(job.company, cooldown_days):
                record = ApplicationRecord(
                    run_id=run_id,
                    fingerprint=job.fingerprint,
                    job=job,
                    match=match,
                    status=ApplicationStatus.SKIPPED_COOLDOWN,
                    message=f"Applied to {job.company} within the last {cooldown_days} days.",
                )
                summary.skipped_count += 1
                self.storage.save_application(record)
                summary.records.append(record)
                continue

            # Enforce nightly cap
            if applied_or_attempted >= self.max_apps:
                record = ApplicationRecord(
                    run_id=run_id,
                    fingerprint=job.fingerprint,
                    job=job,
                    match=match,
                    status=ApplicationStatus.SKIPPED_LIMIT,
                    message=f"Nightly application cap ({self.max_apps}) reached; queued for next run.",
                )
                summary.skipped_count += 1
                self.storage.save_application(record)
                summary.records.append(record)
                continue

            # Tailor cover letter & screening answers
            materials = await self.tailor.tailor(job, match)

            # Polite randomized delay between live applications
            if not effective_dry_run and applied_or_attempted > 0:
                lo, hi = self.apply_delay
                if hi > 0:
                    await asyncio.sleep(random.uniform(max(0, lo), max(lo, hi)))

            result = await self.router.apply(
                job=job,
                profile=self.profile,
                materials=materials,
                dry_run=effective_dry_run,
            )
            if result.status != ApplicationStatus.SKIPPED_BOT_BLOCKED:
                applied_or_attempted += 1

            record = ApplicationRecord(
                run_id=run_id,
                fingerprint=job.fingerprint,
                job=job,
                match=match,
                status=result.status,
                message=result.message,
                blocker_type=result.blocker_type,
                cover_letter=(
                    None
                    if result.status == ApplicationStatus.SKIPPED_BOT_BLOCKED
                    else materials.cover_letter
                ),
                tailored_resume_path=(
                    None
                    if result.status == ApplicationStatus.SKIPPED_BOT_BLOCKED
                    else materials.tailored_resume_path
                ),
                screening_answers=materials.screening_answers,
                screenshot_path=result.screenshot_path,
            )
            if result.status == ApplicationStatus.SUBMITTED:
                summary.submitted_count += 1
            elif result.status == ApplicationStatus.DRY_RUN:
                summary.dry_run_count += 1
            elif result.status == ApplicationStatus.NEEDS_MANUAL_REVIEW:
                summary.manual_review_count += 1
            elif result.status == ApplicationStatus.FAILED:
                summary.failed_count += 1
            else:
                summary.skipped_count += 1

            self.storage.save_application(record)
            summary.records.append(record)

        summary.finished_at = datetime.now(timezone.utc)
        self.storage.save_run(summary)

        html_path, md_path = self.renderer.save_reports(summary)
        notify_results: dict[str, str] = {}
        if send_report:
            html_body = html_path.read_text(encoding="utf-8")
            md_body = md_path.read_text(encoding="utf-8")
            notify_results = await self.notifier.send_all(summary, html_body, md_body)

        return summary, html_path, md_path, notify_results

    async def send_morning_report(
        self, run_id: str | None = None
    ) -> tuple[RunSummary | None, Path | None, Path | None, dict[str, str]]:
        summary = self.storage.get_run_summary(run_id=run_id)
        if not summary:
            return None, None, None, {}
        html_path, md_path = self.renderer.save_reports(summary)
        html_body = html_path.read_text(encoding="utf-8")
        md_body = md_path.read_text(encoding="utf-8")
        notify_results = await self.notifier.send_all(summary, html_body, md_body)
        return summary, html_path, md_path, notify_results
