from __future__ import annotations

from tpm_agent.appliers.ats_playwright import ATSPlaywrightApplier
from tpm_agent.appliers.base import JobApplier
from tpm_agent.appliers.otp_reader import ImapOtpReader
from tpm_agent.appliers.portal_playwright import PortalPlaywrightApplier
from tpm_agent.config import AppSettings, CandidateProfile
from tpm_agent.models import (
    ApplicationStatus,
    ApplyResult,
    JobPosting,
    SourceType,
    TailoredMaterials,
)
from tpm_agent.security import is_safe_public_url


PORTAL_SOURCES = {
    SourceType.LINKEDIN,
    SourceType.INDEED,
    SourceType.GLASSDOOR,
    SourceType.WELLFOUND,
    SourceType.YC_WORK_AT_A_STARTUP,
}


class ApplierRouter:
    """Selects the right applier implementation for each discovered job posting."""

    def __init__(
        self,
        settings: AppSettings,
        ats_applier: JobApplier | None = None,
        portal_applier: JobApplier | None = None,
    ) -> None:
        self.ats_applier = ats_applier or ATSPlaywrightApplier(
            otp_reader=ImapOtpReader(settings)
        )
        self.portal_applier = portal_applier or PortalPlaywrightApplier(settings=settings)

    def select(self, job: JobPosting) -> JobApplier:
        if job.source in PORTAL_SOURCES:
            return self.portal_applier
        return self.ats_applier

    async def apply(
        self,
        job: JobPosting,
        profile: CandidateProfile,
        materials: TailoredMaterials,
        dry_run: bool = True,
    ) -> ApplyResult:
        if not is_safe_public_url(job.effective_apply_url):
            return ApplyResult(
                status=ApplicationStatus.FAILED,
                message="Blocked unsafe or non-public apply URL (SSRF security guardrail).",
                applier_name="security_guard",
                blocker_type="unsafe_url",
            )
        applier = self.select(job)
        return await applier.apply(
            job=job,
            profile=profile,
            materials=materials,
            dry_run=dry_run,
        )
