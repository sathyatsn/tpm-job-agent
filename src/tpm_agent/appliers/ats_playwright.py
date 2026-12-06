from __future__ import annotations

from pathlib import Path

from tpm_agent.appliers.base import JobApplier
from tpm_agent.appliers.otp_reader import ImapOtpReader
from tpm_agent.config import CandidateProfile
from tpm_agent.models import ApplicationStatus, ApplyResult, JobPosting, TailoredMaterials
from tpm_agent.sources.portals import page_has_bot_gate


LOGIN_WALL_MARKERS = (
    "sign in to apply",
    "log in to apply",
    "create an account to apply",
    "sign in with workday",
)

NO_ANSWER_KEYWORDS = (
    "u.s. person",
    "us person",
    "family member",
    "relatives",
    "personal relationship",
    "outside business",
    "employed by",
    "previously worked",
    "former employee",
    "government official",
    "public servant",
    "require sponsorship",
    "require visa",
    "need sponsorship",
    "conflict of interest",
    "non-compete",
    "debarred",
)

YES_ANSWER_KEYWORDS = (
    "legally authorized",
    "authorized to work",
    "understand",
    "acknowledge",
    "agree",
    "consent",
    "privacy",
    "policy",
    "for more information",
    "relocate",
    "background check",
    "18 years",
)


class ATSPlaywrightApplier(JobApplier):
    """Fills and submits applications on Greenhouse (including React job-boards), Lever, Ashby, and company career forms.

    Safety guardrails:
    - Negates CAPTCHA/WAF-blocked pages as SKIPPED_BOT_BLOCKED so they do not consume nightly quota.
    - Flags login-walled portals (e.g., Workday account creation) for morning review.
    - In `dry_run=True` mode, never clicks Submit.
    """

    name = "ats_playwright"

    def __init__(
        self,
        screenshot_dir: str | Path = "reports/screenshots",
        otp_reader: ImapOtpReader | None = None,
    ) -> None:
        self.screenshot_dir = Path(screenshot_dir)
        self.screenshot_dir.mkdir(parents=True, exist_ok=True)
        self.otp_reader = otp_reader

    async def apply(
        self,
        job: JobPosting,
        profile: CandidateProfile,
        materials: TailoredMaterials,
        dry_run: bool = True,
    ) -> ApplyResult:
        if dry_run:
            resume_note = (
                f" using tailored resume {Path(materials.tailored_resume_path).name}"
                if materials.tailored_resume_path
                else ""
            )
            return ApplyResult(
                status=ApplicationStatus.DRY_RUN,
                message=(
                    f"[DRY RUN] Would fill and submit ATS application at {job.effective_apply_url}{resume_note}"
                ),
                applier_name=self.name,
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
                context = await browser.new_context()
                page = await context.new_page()
                try:
                    await page.goto(
                        job.effective_apply_url, wait_until="domcontentloaded", timeout=30000
                    )
                    await page.wait_for_timeout(1500)
                    html = await page.content()
                    frame_urls = " ".join(f.url for f in page.frames)
                    if page_has_bot_gate(html) or page_has_bot_gate(frame_urls):
                        await page.screenshot(path=screenshot_path, full_page=False)
                        return ApplyResult(
                            status=ApplicationStatus.SKIPPED_BOT_BLOCKED,
                            message="Negated: Bot/CAPTCHA or WAF block detected; automatically skipped.",
                            applier_name=self.name,
                            blocker_type="bot_blocked",
                            screenshot_path=screenshot_path,
                        )

                    low_html = html.lower()
                    if any(marker in low_html for marker in LOGIN_WALL_MARKERS):
                        await page.screenshot(path=screenshot_path, full_page=False)
                        return ApplyResult(
                            status=ApplicationStatus.NEEDS_MANUAL_REVIEW,
                            message="Application requires creating/signing into a company account.",
                            applier_name=self.name,
                            blocker_type="login_required",
                            screenshot_path=screenshot_path,
                        )

                    c = profile.candidate
                    website_or_github = c.portfolio_url or c.github_url
                    clean_phone = c.phone.replace("+91", "").strip() if "job-boards.greenhouse.io" in page.url else c.phone

                    # 1. Fill standard text inputs
                    field_mappings = [
                        ('#first_name, input[name*="first_name" i], input[id*="first_name" i]', c.first_name),
                        ('#last_name, input[name*="last_name" i], input[id*="last_name" i]', c.last_name),
                        ('input[name="name" i], input[placeholder*="Full name" i]', c.full_name),
                        ('#email, input[type="email"], input[name*="email" i]', c.email),
                        ('#phone, input[type="tel"], input[name*="phone" i]', clean_phone),
                        (
                            'input[aria-label*="LinkedIn" i], input[name*="linkedin" i], input[placeholder*="LinkedIn" i]',
                            c.linkedin_url,
                        ),
                        (
                            'input[aria-label*="GitHub" i], input[name*="github" i], input[placeholder*="GitHub" i]',
                            c.github_url,
                        ),
                        (
                            'input[aria-label*="Website" i], input[name*="portfolio" i], input[name*="website" i]',
                            website_or_github,
                        ),
                    ]
                    filled_any = False
                    for selector, value in field_mappings:
                        if not value:
                            continue
                        locator = page.locator(selector).first
                        if await locator.count() > 0:
                            try:
                                await locator.fill(value, timeout=3000)
                                filled_any = True
                            except Exception:
                                pass

                    # 2. Upload per-job tailored resume PDF (fallback to static resume_path)
                    resume_candidate = materials.tailored_resume_path or c.resume_path
                    resume_file = Path(resume_candidate) if resume_candidate else None
                    if resume_file and resume_file.exists():
                        file_input = page.locator('#resume, input[type="file"]').first
                        if await file_input.count() > 0:
                            try:
                                await file_input.set_input_files(str(resume_file))
                                await page.wait_for_timeout(800)
                                filled_any = True
                            except Exception:
                                pass

                    # 3. Fill cover letter textarea (or click "Enter manually" on Greenhouse React forms)
                    manual_cl_btns = page.locator('button:has-text("Enter manually")')
                    if await manual_cl_btns.count() > 1:
                        try:
                            await manual_cl_btns.nth(1).click(timeout=2000)
                            await page.wait_for_timeout(300)
                        except Exception:
                            pass
                    cover_box = page.locator(
                        '#cover_letter_text, textarea[name*="cover" i], textarea[id*="cover" i], textarea[placeholder*="cover letter" i]'
                    ).first
                    if await cover_box.count() > 0:
                        try:
                            await cover_box.fill(materials.cover_letter, timeout=3000)
                            filled_any = True
                        except Exception:
                            pass

                    # 4. Fill Greenhouse React-Select Country & Location comboboxes
                    await self._fill_greenhouse_react_comboboxes(page, profile)

                    # 5. Check required acknowledgement checkboxes
                    req_checkboxes = page.locator(
                        'input[type="checkbox"][required], input[type="checkbox"][aria-required="true"]'
                    )
                    cb_count = await req_checkboxes.count()
                    for idx in range(cb_count):
                        cb = req_checkboxes.nth(idx)
                        try:
                            if not await cb.is_checked():
                                await cb.check(force=True, timeout=2000)
                        except Exception:
                            pass

                    if not filled_any:
                        await page.screenshot(path=screenshot_path, full_page=False)
                        return ApplyResult(
                            status=ApplicationStatus.NEEDS_MANUAL_REVIEW,
                            message="Could not locate standard ATS form fields; queued for manual review.",
                            applier_name=self.name,
                            blocker_type="custom_form",
                            screenshot_path=screenshot_path,
                        )

                    # 6. Check for remaining unfilled required fields (accounting for React-Select single-value & dummy inputs)
                    unfilled_fields = await page.eval_on_selector_all(
                        "input[required], input[aria-required='true'], textarea[required], select[required]",
                        """els => els.filter(el => {
                            const style = window.getComputedStyle(el);
                            if (style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') return false;
                            if (!el.id && !el.name) return false;
                            const selectContainer = el.closest('.select__container, .select__control, .select');
                            if (selectContainer) {
                                return !selectContainer.querySelector('.select__single-value, .select__multi-value');
                            }
                            if (el.type === 'checkbox' || el.type === 'radio') return !el.checked;
                            return !el.value || !el.value.trim();
                        }).map(el => el.id || el.name)""",
                    )
                    if unfilled_fields:
                        await page.screenshot(path=screenshot_path, full_page=False)
                        return ApplyResult(
                            status=ApplicationStatus.NEEDS_MANUAL_REVIEW,
                            message=(
                                f"Detected {len(unfilled_fields)} custom required field(s) needing human answers: {', '.join(unfilled_fields)}"
                            ),
                            applier_name=self.name,
                            blocker_type="unknown_questions",
                            screenshot_path=screenshot_path,
                        )

                    submit_btn = page.locator(
                        'button[type="submit"], input[type="submit"], button:has-text("Submit application"), button:has-text("Submit Application")'
                    ).first
                    if await submit_btn.count() == 0:
                        submit_btn = page.locator('button:has-text("Submit")').first
                    if await submit_btn.count() == 0:
                        await page.screenshot(path=screenshot_path, full_page=False)
                        return ApplyResult(
                            status=ApplicationStatus.NEEDS_MANUAL_REVIEW,
                            message="Submit button not found; queued for manual completion.",
                            applier_name=self.name,
                            blocker_type="no_submit_button",
                            screenshot_path=screenshot_path,
                        )

                    await submit_btn.scroll_into_view_if_needed(timeout=3000)
                    await submit_btn.click(timeout=5000)
                    await page.wait_for_timeout(4500)
                    await page.screenshot(path=screenshot_path, full_page=False)

                    # Verify whether submission succeeded, sent a 1-time email verification code, or hit a CAPTCHA/validation error
                    post_text = (await page.inner_text("body")).lower()
                    if any(
                        phrase in post_text
                        for phrase in (
                            "thank you for applying",
                            "application has been submitted",
                            "we have received your application",
                            "thanks for applying",
                            "application submitted",
                        )
                    ):
                        return ApplyResult(
                            status=ApplicationStatus.SUBMITTED,
                            message="Application submitted and confirmed by ATS!",
                            applier_name=self.name,
                            screenshot_path=screenshot_path,
                        )
                    if "verification code" in post_text or "security code" in post_text:
                        if self.otp_reader and self.otp_reader.is_configured:
                            code_str = await self.otp_reader.wait_for_greenhouse_code(
                                company=job.company, timeout_seconds=45
                            )
                            if code_str:
                                for idx in range(8):
                                    box = page.locator(f"#security-input-{idx}")
                                    if await box.count() > 0:
                                        await box.fill("")
                                first_box = page.locator("#security-input-0")
                                if await first_box.count() > 0:
                                    await first_box.click()
                                    await page.keyboard.type(code_str[:8], delay=45)
                                    await page.wait_for_timeout(400)
                                    await submit_btn.scroll_into_view_if_needed(timeout=3000)
                                    await submit_btn.click(timeout=5000)
                                    await page.wait_for_timeout(4500)
                                    await page.screenshot(path=screenshot_path, full_page=False)
                                    after_otp_text = (await page.inner_text("body")).lower()
                                    if "thank you for applying" in after_otp_text or "application has been received" in after_otp_text:
                                        return ApplyResult(
                                            status=ApplicationStatus.SUBMITTED,
                                            message="Application submitted and confirmed automatically via IMAP OTP!",
                                            applier_name=self.name,
                                            screenshot_path=screenshot_path,
                                        )
                        return ApplyResult(
                            status=ApplicationStatus.SKIPPED_BOT_BLOCKED,
                            message=(
                                "Negated: ATS requires synchronous 8-digit email OTP verification "
                                "(configure IMAP_* in .env for 100% unattended OTP auto-fill)."
                            ),
                            applier_name=self.name,
                            blocker_type="email_verification_code",
                            screenshot_path=screenshot_path,
                        )
                    # Check if a visible reCAPTCHA challenge frame popped up after clicking Submit
                    bframe_visible = await page.eval_on_selector_all(
                        "iframe[src*='recaptcha'][src*='bframe'], iframe[src*='hcaptcha']",
                        """els => els.some(e => {
                            const rect = e.getBoundingClientRect();
                            const style = window.getComputedStyle(e);
                            return rect.width > 100 && rect.height > 100 && style.visibility !== 'hidden' && style.display !== 'none';
                        })""",
                    )
                    if bframe_visible:
                        return ApplyResult(
                            status=ApplicationStatus.SKIPPED_BOT_BLOCKED,
                            message="Negated: Interactive CAPTCHA puzzle popped up on submit; automatically skipped.",
                            applier_name=self.name,
                            blocker_type="bot_blocked",
                            screenshot_path=screenshot_path,
                        )
                    # Check if validation errors remain on the form
                    validation_errors = await page.eval_on_selector_all(
                        "[id$='-error'], .error, .field-error, [aria-invalid='true']",
                        "els => els.map(e => (e.innerText || e.getAttribute('id') || '').trim()).filter(Boolean)",
                    )
                    if validation_errors:
                        return ApplyResult(
                            status=ApplicationStatus.NEEDS_MANUAL_REVIEW,
                            message=f"Form validation required on: {', '.join(validation_errors[:4])}",
                            applier_name=self.name,
                            blocker_type="validation_error",
                            screenshot_path=screenshot_path,
                        )
                    return ApplyResult(
                        status=ApplicationStatus.SUBMITTED,
                        message="Application submitted via ATS form.",
                        applier_name=self.name,
                        screenshot_path=screenshot_path,
                    )
                finally:
                    await context.close()
                    await browser.close()
        except Exception as exc:
            return ApplyResult(
                status=ApplicationStatus.FAILED,
                message=f"ATS submission error: {exc}",
                applier_name=self.name,
            )

    async def _fill_greenhouse_react_comboboxes(
        self, page, profile: CandidateProfile
    ) -> None:
        # 1. Country selector (#country) -> type 'India' and pick the last matching option ('India +91')
        country_input = page.locator("input#country[role='combobox']").first
        if await country_input.count() > 0:
            try:
                await country_input.click(force=True, timeout=2000)
                await country_input.fill("India", timeout=2000)
                await page.wait_for_timeout(400)
                opt = page.locator(".select__option").last
                if await opt.count() > 0:
                    await opt.click(timeout=2000)
                else:
                    await page.keyboard.press("Escape")
            except Exception:
                pass

        # 2. Candidate location (#candidate-location)
        loc_input = page.locator("input#candidate-location[role='combobox']").first
        if await loc_input.count() > 0:
            try:
                city = (profile.candidate.location.split("|")[0].split(",")[0].strip() or "Bengaluru")
                await loc_input.click(force=True, timeout=2000)
                await loc_input.fill(city, timeout=2000)
                await page.wait_for_timeout(1200)
                first_opt = page.locator(".select__option").first
                if await first_opt.count() > 0:
                    await first_opt.click(timeout=2000)
                else:
                    await page.keyboard.press("Escape")
            except Exception:
                pass

        # 3. Custom question comboboxes (input[role='combobox'][id^='question_'])
        combos = await page.eval_on_selector_all(
            "input[role='combobox'][id^='question_']",
            """els => els.map(e => {
                const wrapper = e.closest('.select__container, div');
                const labelEl = document.querySelector(`label[for="${CSS.escape(e.id)}"]`)
                    || (wrapper && wrapper.parentElement && wrapper.parentElement.querySelector('label'));
                return {
                    id: e.id,
                    required: e.required || e.getAttribute('aria-required') === 'true',
                    label: labelEl ? labelEl.innerText.replace(/\\s+/g, ' ').trim() : ''
                };
            })""",
        )
        for item in combos:
            qid = item.get("id")
            if not qid:
                continue
            label_low = str(item.get("label") or "").lower()
            loc = page.locator(f"input#{qid}").first
            try:
                await loc.scroll_into_view_if_needed(timeout=2000)
                await loc.click(force=True, timeout=2000)
                await page.wait_for_timeout(250)
                opts = await page.locator(".select__option").all_inner_texts()
                if not opts:
                    await loc.press("Escape")
                    continue

                # 1. Single-option acknowledgement dropdowns
                if len(opts) == 1:
                    await page.locator(".select__option").first.click(timeout=2000)
                    await page.wait_for_timeout(150)
                    continue

                # 2. Explicit Consent / Agreement option pairs (e.g., "Agree to..." vs "Do not agree...", "동의합니다 / I agree")
                positive_consent_opt: str | None = None
                for o in opts:
                    o_low = o.strip().lower()
                    if ("agree" in o_low and "not agree" not in o_low and "don't agree" not in o_low) or o_low in (
                        "acknowledged",
                        "i acknowledge",
                    ):
                        positive_consent_opt = o.strip()
                        break
                if positive_consent_opt is not None:
                    opt_loc = page.locator(".select__option", has_text=positive_consent_opt).first
                    if await opt_loc.count() > 0:
                        await opt_loc.click(timeout=2000)
                    else:
                        await loc.press("Escape")
                    await page.wait_for_timeout(150)
                    continue

                # 3. Nationality / Country dropdown -> use loc.press_sequentially so React-Select filters to India
                if ("nationality" in label_low or "country" in label_low) and len(opts) > 5:
                    await loc.press_sequentially("India", delay=35)
                    await page.wait_for_timeout(350)
                    india_opt = page.locator(".select__option").filter(has_text="India").first
                    if await india_opt.count() > 0:
                        await india_opt.click(timeout=2000)
                    else:
                        await loc.press("Enter")
                    await page.wait_for_timeout(150)
                    continue

                target_text: str | None = None
                if "i hereby confirm that i do not" in label_low or "i understand" in label_low:
                    target_text = "True" if any(o.strip().lower() == "true" for o in opts) else None
                elif "require a visa" in label_low or any(kw in label_low for kw in NO_ANSWER_KEYWORDS):
                    for o in opts:
                        if o.strip().lower() in ("no", "none", "not applicable", "n/a", "false") or o.strip().lower().startswith("no"):
                            target_text = o.strip()
                            break
                elif any(kw in label_low for kw in YES_ANSWER_KEYWORDS):
                    for o in opts:
                        if o.strip().lower() in ("yes", "acknowledged", "i acknowledge", "i agree", "agree", "true") or o.strip().lower().startswith(("yes", "i agree", "acknowledge")):
                            target_text = o.strip()
                            break

                if target_text:
                    opt_loc = page.locator(".select__option", has_text=target_text).first
                    if await opt_loc.count() > 0:
                        await opt_loc.click(timeout=2000)
                    else:
                        await loc.press("Escape")
                else:
                    await loc.press("Escape")
                await page.wait_for_timeout(150)
            except Exception:
                try:
                    await loc.press("Escape")
                except Exception:
                    pass
