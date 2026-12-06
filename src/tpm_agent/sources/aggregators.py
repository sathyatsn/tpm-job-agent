from __future__ import annotations

import xml.etree.ElementTree as ET
from hashlib import sha256

import httpx

from tpm_agent.config import AggregatorsConfig, AppSettings
from tpm_agent.models import JobPosting, SourceType
from tpm_agent.sources.base import JobSource, matches_queries, strip_html


class AggregatorsSource(JobSource):
    """Fetches TPM roles from Remotive, Adzuna, and configured RSS/Atom feeds."""

    name = "aggregators"

    def __init__(
        self,
        config: AggregatorsConfig,
        settings: AppSettings,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.config = config
        self.settings = settings
        self._client = client

    async def fetch_jobs(self, queries: list[str]) -> list[JobPosting]:
        results: list[JobPosting] = []
        close_client = self._client is None
        client = self._client or httpx.AsyncClient(timeout=20.0, follow_redirects=True)
        try:
            if self.config.remotive.get("enabled", True):
                results.extend(await self._fetch_remotive(client, queries))
            if self.config.adzuna.get("enabled", False):
                results.extend(await self._fetch_adzuna(client, queries))
            for feed in self.config.rss_feeds:
                if feed.enabled:
                    results.extend(await self._fetch_rss(client, feed.name, feed.url, queries))
        finally:
            if close_client:
                await client.aclose()
        return results

    async def _fetch_remotive(
        self, client: httpx.AsyncClient, queries: list[str]
    ) -> list[JobPosting]:
        jobs: list[JobPosting] = []
        seen: set[str] = set()
        for q in queries or ["Technical Program Manager"]:
            resp = await client.get(
                "https://remotive.com/api/remote-jobs",
                params={"search": q},
            )
            if resp.status_code != 200:
                continue
            for item in resp.json().get("jobs", []):
                ext_id = str(item.get("id"))
                if ext_id in seen:
                    continue
                title = str(item.get("title", "")).strip()
                if not title or not matches_queries(title, queries):
                    continue
                seen.add(ext_id)
                url = str(item.get("url") or "")
                jobs.append(
                    JobPosting(
                        external_id=ext_id,
                        source=SourceType.REMOTIVE,
                        company=str(item.get("company_name") or "Unknown"),
                        title=title,
                        location=str(item.get("candidate_required_location") or "Remote"),
                        url=url,
                        apply_url=url,
                        description=strip_html(str(item.get("description") or "")),
                        remote=True,
                    )
                )
        return jobs

    async def _fetch_adzuna(
        self, client: httpx.AsyncClient, queries: list[str]
    ) -> list[JobPosting]:
        app_id = self.settings.adzuna_app_id
        app_key = self.settings.adzuna_app_key
        if not app_id or not app_key:
            return []
        country = str(self.config.adzuna.get("country", "us"))
        jobs: list[JobPosting] = []
        seen: set[str] = set()
        for q in queries or ["Technical Program Manager"]:
            resp = await client.get(
                f"https://api.adzuna.com/v1/api/jobs/{country}/search/1",
                params={
                    "app_id": app_id,
                    "app_key": app_key,
                    "what": q,
                    "results_per_page": 20,
                },
            )
            if resp.status_code != 200:
                continue
            for item in resp.json().get("results", []):
                ext_id = str(item.get("id"))
                if ext_id in seen:
                    continue
                title = str(item.get("title", "")).strip()
                if not title or not matches_queries(title, queries):
                    continue
                seen.add(ext_id)
                url = str(item.get("redirect_url") or "")
                location = str((item.get("location") or {}).get("display_name") or "Unknown")
                jobs.append(
                    JobPosting(
                        external_id=ext_id,
                        source=SourceType.ADZUNA,
                        company=str((item.get("company") or {}).get("display_name") or "Unknown"),
                        title=title,
                        location=location,
                        url=url,
                        apply_url=url,
                        description=strip_html(str(item.get("description") or "")),
                        remote="remote" in location.lower() or "remote" in title.lower(),
                        salary_min=int(item["salary_min"]) if item.get("salary_min") else None,
                        salary_max=int(item["salary_max"]) if item.get("salary_max") else None,
                    )
                )
        return jobs

    async def _fetch_rss(
        self, client: httpx.AsyncClient, feed_name: str, url: str, queries: list[str]
    ) -> list[JobPosting]:
        resp = await client.get(url)
        if resp.status_code != 200:
            return []
        jobs: list[JobPosting] = []
        try:
            root = ET.fromstring(resp.text)
        except ET.ParseError:
            return []

        items = root.findall(".//item")
        for item in items:
            raw_title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            desc = strip_html(item.findtext("description") or "")
            if not raw_title or not link:
                continue
            # Many RSS feeds format as "Company: Role Title"
            if ":" in raw_title:
                company_part, title_part = raw_title.split(":", 1)
                company = company_part.strip()
                title = title_part.strip()
            else:
                company = feed_name
                title = raw_title
            if not matches_queries(title, queries):
                continue
            ext_id = sha256(link.encode("utf-8")).hexdigest()[:16]
            jobs.append(
                JobPosting(
                    external_id=ext_id,
                    source=SourceType.RSS,
                    company=company,
                    title=title,
                    location="Remote" if "remote" in (title + desc).lower() else "Unknown",
                    url=link,
                    apply_url=link,
                    description=desc,
                    remote="remote" in (title + desc).lower(),
                    metadata={"feed_name": feed_name},
                )
            )
        return jobs
