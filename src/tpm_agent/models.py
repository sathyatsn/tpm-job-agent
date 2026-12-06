from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from hashlib import sha256
from typing import Any

from pydantic import BaseModel, Field


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class SourceType(str, Enum):
    GREENHOUSE = "greenhouse"
    LEVER = "lever"
    ASHBY = "ashby"
    REMOTIVE = "remotive"
    ADZUNA = "adzuna"
    RSS = "rss"
    COMPANY_WEBSITE = "company_website"
    LINKEDIN = "linkedin"
    INDEED = "indeed"
    GLASSDOOR = "glassdoor"
    WELLFOUND = "wellfound"
    YC_WORK_AT_A_STARTUP = "yc_work_at_a_startup"


class ApplicationStatus(str, Enum):
    DISCOVERED = "discovered"
    SUBMITTED = "submitted"
    DRY_RUN = "dry_run"
    NEEDS_MANUAL_REVIEW = "needs_manual_review"
    SKIPPED_BOT_BLOCKED = "skipped_bot_blocked"
    SKIPPED_LOW_SCORE = "skipped_low_score"
    SKIPPED_DUPLICATE = "skipped_duplicate"
    SKIPPED_COOLDOWN = "skipped_cooldown"
    SKIPPED_LIMIT = "skipped_limit"
    FAILED = "failed"


class JobPosting(BaseModel):
    """Normalized representation of a job posting from any portal, ATS, or company site."""

    external_id: str
    source: SourceType
    company: str
    title: str
    location: str = "Unknown"
    url: str
    apply_url: str | None = None
    description: str = ""
    remote: bool = False
    salary_min: int | None = None
    salary_max: int | None = None
    posted_at: datetime | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    @property
    def fingerprint(self) -> str:
        """Stable deduplication hash across portals for the same company + role + apply URL."""
        normalized_company = " ".join(self.company.lower().split())
        normalized_title = " ".join(self.title.lower().split())
        raw = f"{normalized_company}|{normalized_title}|{self.source.value}|{self.external_id}"
        return sha256(raw.encode("utf-8")).hexdigest()[:24]

    @property
    def effective_apply_url(self) -> str:
        return self.apply_url or self.url


class MatchResult(BaseModel):
    """Result of scoring a job posting against the candidate's TPM profile."""

    score: float = Field(ge=0.0, le=100.0)
    passed: bool
    reasons: list[str] = Field(default_factory=list)
    matched_skills: list[str] = Field(default_factory=list)
    red_flags: list[str] = Field(default_factory=list)


class TailoredMaterials(BaseModel):
    """Job-specific cover letter, tailored PDF resume, and screening question answers."""

    cover_letter: str
    screening_answers: dict[str, str] = Field(default_factory=dict)
    resume_focus_notes: list[str] = Field(default_factory=list)
    tailored_resume_path: str | None = None
    generated_by_llm: bool = False


class ApplyResult(BaseModel):
    """Outcome of attempting to apply to a single job posting."""

    status: ApplicationStatus
    message: str
    applier_name: str
    blocker_type: str | None = None  # e.g., "captcha", "login_required", "unknown_questions"
    screenshot_path: str | None = None
    applied_at: datetime = Field(default_factory=utc_now)


class ApplicationRecord(BaseModel):
    """Persisted record of a discovered job and its application outcome."""

    id: int | None = None
    run_id: str
    fingerprint: str
    job: JobPosting
    match: MatchResult
    status: ApplicationStatus
    message: str = ""
    blocker_type: str | None = None
    cover_letter: str | None = None
    tailored_resume_path: str | None = None
    screening_answers: dict[str, str] = Field(default_factory=dict)
    screenshot_path: str | None = None
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class RunSummary(BaseModel):
    """Summary of an overnight discovery & application run for the morning report."""

    run_id: str
    started_at: datetime
    finished_at: datetime | None = None
    dry_run: bool = True
    total_discovered: int = 0
    total_new: int = 0
    total_qualified: int = 0
    submitted_count: int = 0
    dry_run_count: int = 0
    manual_review_count: int = 0
    skipped_count: int = 0
    failed_count: int = 0
    source_errors: dict[str, str] = Field(default_factory=dict)
    records: list[ApplicationRecord] = Field(default_factory=list)
