from __future__ import annotations

from abc import ABC, abstractmethod

from tpm_agent.config import CandidateProfile
from tpm_agent.models import ApplyResult, JobPosting, TailoredMaterials


class JobApplier(ABC):
    """Base interface for automated job application submitters."""

    name: str = "base_applier"

    @abstractmethod
    async def apply(
        self,
        job: JobPosting,
        profile: CandidateProfile,
        materials: TailoredMaterials,
        dry_run: bool = True,
    ) -> ApplyResult:
        """Attempt to submit an application (or simulate in dry_run mode)."""
