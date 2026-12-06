from __future__ import annotations

import json
from hashlib import sha256
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from tpm_agent.config import CompanyWebsiteTarget
from tpm_agent.models import JobPosting, SourceType
from tpm_agent.sources.base import JobSource, matches_queries, strip_html


def detect_embedded_ats(url: str) -> str | None:
    low = url.lower()
    if "boards.greenhouse.io" in low or "job-boards.greenhouse.io" in low:
        return "greenhouse"
    if "jobs.lever.co" in low:
        return "lever"
    if "jobs.ashbyhq.com" in low:
        return "ashby"
    if "myworkdayjobs.com" in low:
        return "workday"
    if "icims.com" in low:
        return "icims"
    if "smartrecruiters.com" in low:
        return "smartrecruiters"
    return None


class CompanyCareerWebsiteSource(JobSource):
    """Discovers TPM roles directly from specific company career pages.

    Extraction strategy (in priority order):
    1. Schema.org `JobPosting` JSON-LD blocks embedded in the career page.
    2. Semantic anchor links pointing to job detail pages or embedded ATS boards
       (Greenhouse, Lever, Ashby, Workday, SmartRecruiters, etc.) matching TPM queries.
    """

    name = "company_website"

    def __init__(
        self,
        targets: list[CompanyWebsiteTarget],
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.targets = [t for t in targets if t.enabled]
        self._client = client

    async def fetch_jobs(self, queries: list[str]) -> list[JobPosting]:
        if not self.targets:
            return []

        results: list[JobPosting] = []
        close_client = self._client is None
        client = self._client or httpx.AsyncClient(
            timeout=20.0,
            follow_redirects=True,
            headers={
                "User-Agent": (
                    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
                )
            },
        )
        try:
            for target in self.targets:
                try:
                    resp = await client.get(target.url)
                except httpx.HTTPError:
                    continue
                if resp.status_code != 200:
                    continue
                html = resp.text
                extracted = self.parse_career_html(
                    html=html,
                    base_url=str(resp.url),
                    company=target.company,
                    queries=queries,
                )
                results.extend(extracted)
        finally:
            if close_client:
                await client.aclose()
        return results

    def parse_career_html(
        self,
        html: str,
        base_url: str,
        company: str,
        queries: list[str],
    ) -> list[JobPosting]:
        soup = BeautifulSoup(html, "lxml")
        jobs: list[JobPosting] = []
        seen_urls: set[str] = set()

        # 1. Parse Schema.org JobPosting JSON-LD scripts
        for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
            raw = script.string or script.get_text() or ""
            if not raw.strip():
                continue
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                continue
            nodes = data if isinstance(data, list) else [data]
            expanded: list[dict] = []
            for node in nodes:
                if isinstance(node, dict) and "@graph" in node and isinstance(node["@graph"], list):
                    expanded.extend([g for g in node["@graph"] if isinstance(g, dict)])
                elif isinstance(node, dict):
                    expanded.append(node)

            for node in expanded:
                node_type = node.get("@type")
                if node_type != "JobPosting" and not (
                    isinstance(node_type, list) and "JobPosting" in node_type
                ):
                    continue
                title = str(node.get("title") or "").strip()
                if not title or not matches_queries(title, queries):
                    continue
                job_url = urljoin(base_url, str(node.get("url") or base_url))
                if job_url in seen_urls:
                    continue
                seen_urls.add(job_url)

                loc = self._extract_jsonld_location(node)
                desc = strip_html(str(node.get("description") or ""))
                remote = (
                    str(node.get("jobLocationType") or "").upper() == "TELECOMMUTE"
                    or "remote" in loc.lower()
                )
                ext_id = sha256(f"{company}|{title}|{job_url}".encode("utf-8")).hexdigest()[:16]
                jobs.append(
                    JobPosting(
                        external_id=ext_id,
                        source=SourceType.COMPANY_WEBSITE,
                        company=company,
                        title=title,
                        location=loc,
                        url=job_url,
                        apply_url=job_url,
                        description=desc,
                        remote=remote,
                        metadata={
                            "career_page": base_url,
                            "detected_ats": detect_embedded_ats(job_url),
                        },
                    )
                )

        # 2. Parse HTML anchor tags whose text matches TPM queries
        for anchor in soup.find_all("a", href=True):
            title = " ".join(anchor.get_text(" ", strip=True).split())
            if not title or len(title) > 160 or not matches_queries(title, queries):
                continue
            href = urljoin(base_url, str(anchor["href"]).strip())
            if not href.startswith(("http://", "https://")) or href in seen_urls:
                continue
            seen_urls.add(href)
            ext_id = sha256(f"{company}|{title}|{href}".encode("utf-8")).hexdigest()[:16]
            jobs.append(
                JobPosting(
                    external_id=ext_id,
                    source=SourceType.COMPANY_WEBSITE,
                    company=company,
                    title=title,
                    location="See posting",
                    url=href,
                    apply_url=href,
                    description="",
                    remote="remote" in title.lower(),
                    metadata={
                        "career_page": base_url,
                        "detected_ats": detect_embedded_ats(href),
                    },
                )
            )
        return jobs

    @staticmethod
    def _extract_jsonld_location(node: dict) -> str:
        loc = node.get("jobLocation")
        if isinstance(loc, list) and loc:
            loc = loc[0]
        if isinstance(loc, dict):
            addr = loc.get("address")
            if isinstance(addr, dict):
                parts = [
                    str(addr.get("addressLocality") or "").strip(),
                    str(addr.get("addressRegion") or "").strip(),
                    str(addr.get("addressCountry") or "").strip(),
                ]
                joined = ", ".join(p for p in parts if p)
                if joined:
                    return joined
            if isinstance(addr, str) and addr.strip():
                return addr.strip()
        if str(node.get("jobLocationType") or "").upper() == "TELECOMMUTE":
            return "Remote"
        return "Unknown"
