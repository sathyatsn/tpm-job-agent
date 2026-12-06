from __future__ import annotations

from pathlib import Path

from tpm_agent.appliers.base import JobApplier
from tpm_agent.config import AppSettings, CandidateProfile
from tpm_agent.models import (
    ApplicationStatus,
    ApplyResult,
    JobPosting,
    SourceType,
    TailoredMaterials,
)
from tpm_agent.sources.portals import page_has_bot_gate


class PortalPlaywrightApplier(JobApplier):
    """Handles portal-native applications (LinkedIn Easy Apply, Indeed, Glassdoor, Wellfound, YC).

    Requires a user-authenticated Playwright storage state file for each portal.
    If no session file exists, or if a CAPTCHA / login gate / complex multi-step question
    is encountered, it flags the role as NEEDS_MANUAL_REVIEW with the pre-tailored materials.
    """

    name = "portal_playwright"

    def __init__(
        self,
        settings: AppSettings,
        screenshot_dir: str | Path = "reports/screenshots",
    ) -> None:
        self.settings = settings
        self.screenshot_dir = Path(screenshot_dir)
        self.screenshot_dir.mkdir(parents=True, exist_ok=True)

    def _storage_state_for(self, source: SourceType) -> Path | None:
        mapping = {
            SourceType.LINKEDIN: self.settings.linkedin_storage_state,
            SourceType.INDEED: self.settings.indeed_storage_state,
            SourceType.WELLFOUND: self.settings.wellfound_storage_state,
        }
        raw = mapping.get(source, "")
        if not raw:
            return None
        path = Path(raw)
        return path if path.exists() else None

    async def apply(
        self,
        job: JobPosting,
        profile: CandidateProfile,
        materials: TailoredMaterials,
        dry_run: bool = True,
    ) -> ApplyResult:
        if dry_run:
            return ApplyResult(
                status=ApplicationStatus.DRY_RUN,
                message=(
                    f"[DRY RUN] Would open {job.source.value} portal listing at {job.effective_apply_url}"
                ),
                applier_name=self.name,
            )

        storage_state = self._storage_state_for(job.source)
        if not storage_state:
            return ApplyResult(
                status=ApplicationStatus.NEEDS_MANUAL_REVIEW,
                message=(
                    f"No authenticated session state saved for {job.source.value}. "
                    "Prepared tailored cover letter & answers for 1-click morning review."
                ),
                applier_name=self.name,
                blocker_type="login_required",
            )

        try:
            from playwright.async_api import async_playwright
        except ImportError:
            return ApplyResult(
                status=ApplicationStatus.NEEDS_MANUAL_REVIEW,
                message="Playwright not installed; queued for manual application.",
                applier_name=self.name,
                blocker_type="missing_playwright",
            )

        screenshot_path = str(self.screenshot_dir / f"{job.fingerprint}.png")
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(headless=True)
                context = await browser.new_context(storage_state=str(storage_state))
                page = await context.new_page()
                try:
                    await page.goto(
                        job.effective_apply_url, wait_until="domcontentloaded", timeout=30000
                    )
                    html = await page.content()
                    frame_urls = " ".join(f.url for f in page.frames)
                    if page_has_bot_gate(html) or page_has_bot_gate(frame_urls):
                        await page.screenshot(path=screenshot_path, full_page=False)
                        return ApplyResult(
                            status=ApplicationStatus.SKIPPED_BOT_BLOCKED,
                            message="Negated: Portal anti-bot/CAPTCHA gate detected; automatically skipped.",
                            applier_name=self.name,
                            blocker_type="bot_blocked",
                            screenshot_path=screenshot_path,
                        )

                    # Look for Easy Apply / Apply Now trigger
                    easy_btn = page.locator(
                        'button:has-text("Easy Apply"), button:has-text("Apply now"), button:has-text("Apply")'
                    ).first
                    if await easy_btn.count() == 0:
                        await page.screenshot(path=screenshot_path, full_page=False)
                        return ApplyResult(
                            status=ApplicationStatus.NEEDS_MANUAL_REVIEW,
                            message="Portal apply button unavailable or already applied; queued for review.",
                            applier_name=self.name,
                            blocker_type="no_apply_button",
                            screenshot_path=screenshot_path,
                        )

                    await easy_btn.click(timeout=5000)
                    await page.wait_for_timeout(1500)
                    await page.screenshot(path=screenshot_path, full_page=False)

                    # Portal multi-step modals often contain custom employer screening questions;
                    # submit only if a direct final Submit button is immediately available.
                    submit_btn = page.locator(
                        'button:has-text("Submit application"), button:has-text("Submit")'
                    ).first
                    if await submit_btn.count() > 0:
                        await submit_btn.click(timeout=5000)
                        await page.wait_for_timeout(2000)
                        await page.screenshot(path=screenshot_path, full_page=False)
                        return ApplyResult(
                            status=ApplicationStatus.SUBMITTED,
                            message=f"Submitted via {job.source.value} quick-apply flow.",
                            applier_name=self.name,
                            screenshot_path=screenshot_path,
                        )

                    return ApplyResult(
                        status=ApplicationStatus.NEEDS_MANUAL_REVIEW,
                        message=(
                            f"Multi-step {job.source.value} application requires custom screening answers; "
                            "flagged for morning review with tailored materials."
                        ),
                        applier_name=self.name,
                        blocker_type="multi_step_portal",
                        screenshot_path=screenshot_path,
                    )
                finally:
                    await context.close()
                    await browser.close()
        except Exception as exc:
            return ApplyResult(
                status=ApplicationStatus.FAILED,
                message=f"Portal apply error: {exc}",
                applier_name=self.name,
            )
