from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class CandidateInfo(BaseModel):
    full_name: str
    first_name: str
    last_name: str
    email: str
    phone: str = ""
    location: str = ""
    linkedin_url: str = ""
    github_url: str = ""
    portfolio_url: str = ""
    resume_path: str = "data/resume_tpm.pdf"
    work_authorization: str = ""
    requires_sponsorship: bool = False
    years_of_experience: int = 5
    notice_period: str = "2 weeks"
    desired_salary_usd: int | None = None


class TargetRolesConfig(BaseModel):
    include_titles: list[str] = Field(
        default_factory=lambda: [
            "Technical Program Manager",
            "Senior Technical Program Manager",
            "Staff Technical Program Manager",
            "Engineering Program Manager",
            "TPM",
        ]
    )
    exclude_titles: list[str] = Field(default_factory=lambda: ["Intern", "Junior", "Coordinator"])
    preferred_locations: list[str] = Field(default_factory=lambda: ["Remote"])
    strict_locations: bool = False
    remote_only: bool = False
    min_experience_years: int | None = None
    max_experience_years: int | None = None
    product_companies_only: bool = False
    exclude_companies: list[str] = Field(default_factory=list)
    min_salary_usd: int | None = None


class SkillsAndDomainsConfig(BaseModel):
    core_skills: list[str] = Field(default_factory=list)
    skill_categories: dict[str, list[str]] = Field(default_factory=dict)
    domain_preferences: list[str] = Field(default_factory=list)


class ExperienceItem(BaseModel):
    company: str
    title: str
    location: str = ""
    dates: str = ""
    bullets: list[str] = Field(default_factory=list)


class ProjectItem(BaseModel):
    name: str
    tech_stack: str = ""
    link_label: str = ""
    bullets: list[str] = Field(default_factory=list)


class EducationItem(BaseModel):
    school: str
    degree: str
    location: str = ""
    dates: str = ""
    leadership: str = ""


class CandidateProfile(BaseModel):
    candidate: CandidateInfo
    target_roles: TargetRolesConfig = Field(default_factory=TargetRolesConfig)
    skills_and_domains: SkillsAndDomainsConfig = Field(default_factory=SkillsAndDomainsConfig)
    summary: str = ""
    highlights: list[str] = Field(default_factory=list)
    experience: list[ExperienceItem] = Field(default_factory=list)
    projects: list[ProjectItem] = Field(default_factory=list)
    education: list[EducationItem] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    screening_answers: dict[str, str] = Field(default_factory=dict)


class GreenhouseBoardTarget(BaseModel):
    company: str
    board_token: str


class LeverBoardTarget(BaseModel):
    company: str
    site: str


class AshbyBoardTarget(BaseModel):
    company: str
    board_name: str


class CompanyWebsiteTarget(BaseModel):
    company: str
    url: str
    enabled: bool = True


class RSSFeedTarget(BaseModel):
    name: str
    url: str
    enabled: bool = True


class AggregatorsConfig(BaseModel):
    remotive: dict[str, Any] = Field(default_factory=lambda: {"enabled": True})
    adzuna: dict[str, Any] = Field(default_factory=lambda: {"enabled": False, "country": "us"})
    rss_feeds: list[RSSFeedTarget] = Field(default_factory=list)


class PortalTargetConfig(BaseModel):
    enabled: bool = True
    easy_apply_only: bool = True
    location: str = "United States"
    max_results_per_query: int = 15


class PortalsConfig(BaseModel):
    linkedin: PortalTargetConfig = Field(default_factory=PortalTargetConfig)
    indeed: PortalTargetConfig = Field(default_factory=PortalTargetConfig)
    glassdoor: PortalTargetConfig = Field(default_factory=PortalTargetConfig)
    wellfound: PortalTargetConfig = Field(default_factory=PortalTargetConfig)
    yc_work_at_a_startup: PortalTargetConfig = Field(default_factory=PortalTargetConfig)


class GuardrailsConfig(BaseModel):
    max_applications_per_night: int = 15
    min_match_score: float = 65.0
    delay_between_applications_seconds: tuple[int, int] = (8, 20)
    never_reapply_same_company_days: int = 30
    flag_on_captcha_or_bot_check: bool = True
    flag_on_unknown_required_questions: bool = True


class TargetsConfig(BaseModel):
    search_queries: list[str] = Field(default_factory=lambda: ["Technical Program Manager"])
    greenhouse_boards: list[GreenhouseBoardTarget] = Field(default_factory=list)
    lever_boards: list[LeverBoardTarget] = Field(default_factory=list)
    ashby_boards: list[AshbyBoardTarget] = Field(default_factory=list)
    company_websites: list[CompanyWebsiteTarget] = Field(default_factory=list)
    aggregators: AggregatorsConfig = Field(default_factory=AggregatorsConfig)
    portals: PortalsConfig = Field(default_factory=PortalsConfig)
    guardrails: GuardrailsConfig = Field(default_factory=GuardrailsConfig)


class AppSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    tpm_agent_dry_run: bool = True
    tpm_agent_db_path: str = "data/tpm_agent.db"
    tpm_agent_report_dir: str = "reports"
    tpm_agent_max_applications_per_night: int | None = None
    tpm_agent_min_match_score: float | None = None

    llm_api_key: str = ""
    llm_base_url: str = "https://api.openai.com/v1"
    llm_model: str = "gpt-4o-mini"

    adzuna_app_id: str = ""
    adzuna_app_key: str = ""

    linkedin_storage_state: str = "data/sessions/linkedin.json"
    indeed_storage_state: str = "data/sessions/indeed.json"
    wellfound_storage_state: str = "data/sessions/wellfound.json"

    smtp_host: str = ""
    smtp_port: int = 587
    smtp_username: str = ""
    smtp_password: str = ""
    email_from: str = ""
    email_to: str = ""
    resend_api_key: str = ""

    imap_host: str = ""
    imap_port: int = 993
    imap_username: str = ""
    imap_password: str = ""

    slack_webhook_url: str = ""
    discord_webhook_url: str = ""
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""


def load_yaml(path: str | Path) -> dict[str, Any]:
    file_path = Path(path)
    if not file_path.exists():
        raise FileNotFoundError(f"Configuration file not found: {file_path}")
    with file_path.open("r", encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    return data or {}


def load_profile(path: str | Path) -> CandidateProfile:
    return CandidateProfile.model_validate(load_yaml(path))


def load_targets(path: str | Path) -> TargetsConfig:
    return TargetsConfig.model_validate(load_yaml(path))
