from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from urllib.parse import quote_plus

from tpm_agent.config import AppSettings, PortalsConfig
from tpm_agent.models import JobPosting, SourceType
from tpm_agent.sources.base import JobSource, matches_queries


CAPTCHA_INTERSTITIAL_MARKERS = (
    "cf-turnstile-response",
    "challenges.cloudflare.com/turnstile",
    "challenges.cloudflare.com/cdn-cgi/challenge-platform",
    "arkoselabs.com",
    "funcaptcha",
)

WAF_INTERSTITIAL_MARKERS = (
    "verify you are human",
    "you don't have permission to access",
    "errors.edgesuite.net",
    "unusual traffic from your computer",
    "please complete the security check",
    "checking your browser before accessing",
    "attention required! | cloudflare",
    "<title>access denied</title>",
    "<title>just a moment...</title>",
)


def page_has_bot_gate(html_or_text: str) -> bool:
    low = html_or_text.lower()
    if any(marker in low for marker in CAPTCHA_INTERSTITIAL_MARKERS):
        return True
    if any(marker in low for marker in WAF_INTERSTITIAL_MARKERS):
        return True
    if "cloudflare turnstile" in low or "access denied" in low[:600]:
        return True
    return False


class MajorPortalsSource(JobSource):
    """Playwright-backed job discovery across LinkedIn, Indeed, Glassdoor, Wellfound, and YC.

    Safety policy:
    - Uses user-saved browser session state if provided (no credential stuffing).
    - Never attempts to solve or bypass CAPTCHAs or anti-bot challenges; instead logs
      the portal gate in `last_warnings` so the morning report alerts the user.
    """

    name = "major_portals"

    def __init__(self, config: PortalsConfig, settings: AppSettings) -> None:
        self.config = config
        self.settings = settings
        self.last_warnings: dict[str, str] = {}

    async def fetch_jobs(self, queries: list[str]) -> list[JobPosting]:
        self.last_warnings = {}
        try:
            from playwright.async_api import async_playwright
        except ImportError:
            self.last_warnings["playwright"] = "Playwright is not installed."
            return []

        enabled_portals = [
            ("linkedin", self.config.linkedin, self.settings.linkedin_storage_state),
            ("indeed", self.config.indeed, self.settings.indeed_storage_state),
            ("glassdoor", self.config.glassdoor, ""),
            ("wellfound", self.config.wellfound, self.settings.wellfound_storage_state),
            ("yc_work_at_a_startup", self.config.yc_work_at_a_startup, ""),
        ]
        active = [(name, cfg, state) for name, cfg, state in enabled_portals if cfg.enabled]
        if not active:
            return []

        results: list[JobPosting] = []
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(headless=True)
                try:
                    for portal_name, portal_cfg, storage_state in active:
                        context_kwargs = {}
                        if storage_state and Path(storage_state).exists():
                            context_kwargs["storage_state"] = storage_state
                        context = await browser.new_context(**context_kwargs)
                        page = await context.new_page()
                        try:
                            for query in queries[:2]:  # Keep overnight portal queries paced
                                url = self._build_search_url(
                                    portal_name, query, portal_cfg.location, portal_cfg.easy_apply_only
                                )
                                await page.goto(url, wait_until="domcontentloaded", timeout=25000)
                                html = await page.content()
                                if page_has_bot_gate(html):
                                    self.last_warnings[portal_name] = (
                                        "Portal presented a CAPTCHA or anti-bot verification gate; "
                                        "skipped automatically (manual review recommended)."
                                    )
                                    break
                                extracted = await self._extract_cards(
                                    page=page,
                                    portal_name=portal_name,
                                    queries=queries,
                                    limit=portal_cfg.max_results_per_query,
                                )
                                results.extend(extracted)
                        except Exception as exc:
                            self.last_warnings[portal_name] = f"Discovery error: {exc}"
                        finally:
                            await context.close()
                finally:
                    await browser.close()
        except Exception as exc:
            self.last_warnings["browser"] = (
                f"Chromium browser unavailable ({exc}). Run 'playwright install chromium' to enable portal discovery."
            )
        return results

    @staticmethod
    def _build_search_url(
        portal_name: str, query: str, location: str, easy_apply_only: bool
    ) -> str:
        q = quote_plus(query)
        loc = quote_plus(location)
        if portal_name == "linkedin":
            easy = "&f_AL=true" if easy_apply_only else ""
            return f"https://www.linkedin.com/jobs/search/?keywords={q}&location={loc}{easy}"
        if portal_name == "indeed":
            return f"https://www.indeed.com/jobs?q={q}&l={loc}"
        if portal_name == "glassdoor":
            return f"https://www.glassdoor.com/Job/jobs.htm?sc.keyword={q}"
        if portal_name == "wellfound":
            return f"https://wellfound.com/jobs?query={q}"
        return f"https://www.workatastartup.com/jobs?query={q}"

    async def _extract_cards(
        self, page, portal_name: str, queries: list[str], limit: int
    ) -> list[JobPosting]:
        source_map = {
            "linkedin": SourceType.LINKEDIN,
            "indeed": SourceType.INDEED,
            "glassdoor": SourceType.GLASSDOOR,
            "wellfound": SourceType.WELLFOUND,
            "yc_work_at_a_startup": SourceType.YC_WORK_AT_A_STARTUP,
        }
        source_type = source_map[portal_name]
        anchors = await page.eval_on_selector_all(
            "a[href]",
            """els => els.slice(0, 300).map(a => ({
                text: (a.innerText || '').trim(),
                href: a.href || ''
            }))""",
        )
        jobs: list[JobPosting] = []
        seen: set[str] = set()
        for item in anchors:
            title = " ".join(str(item.get("text", "")).split())
            href = str(item.get("href", "")).strip()
            if not title or len(title) > 140 or not href or href in seen:
                continue
            if not matches_queries(title, queries):
                continue
            seen.add(href)
            ext_id = sha256(href.encode("utf-8")).hexdigest()[:16]
            jobs.append(
                JobPosting(
                    external_id=ext_id,
                    source=source_type,
                    company=f"{portal_name.replace('_', ' ').title()} Listing",
                    title=title,
                    location="See posting",
                    url=href,
                    apply_url=href,
                    description="",
                    remote="remote" in title.lower(),
                    metadata={"portal": portal_name},
                )
            )
            if len(jobs) >= limit:
                break
        return jobs
