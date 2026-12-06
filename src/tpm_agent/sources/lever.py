from __future__ import annotations

import httpx

from tpm_agent.config import LeverBoardTarget
from tpm_agent.models import JobPosting, SourceType
from tpm_agent.sources.base import JobSource, matches_queries, strip_html


class LeverSource(JobSource):
    """Fetches open roles from public Lever postings APIs."""

    name = "lever"

    def __init__(
        self,
        boards: list[LeverBoardTarget],
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.boards = boards
        self._client = client

    async def fetch_jobs(self, queries: list[str]) -> list[JobPosting]:
        if not self.boards:
            return []

        results: list[JobPosting] = []
        close_client = self._client is None
        client = self._client or httpx.AsyncClient(timeout=20.0, follow_redirects=True)
        try:
            for board in self.boards:
                url = f"https://api.lever.co/v0/postings/{board.site}?mode=json"
                try:
                    resp = await client.get(url)
                    if resp.status_code != 200:
                        continue
                    items = resp.json()
                except Exception:
                    continue
                if not isinstance(items, list):
                    continue
                for item in items:
                    title = str(item.get("text", "")).strip()
                    if not title or not matches_queries(title, queries):
                        continue
                    categories = item.get("categories") or {}
                    location = str(categories.get("location") or "Unknown")
                    hosted_url = str(item.get("hostedUrl") or "")
                    apply_url = str(item.get("applyUrl") or hosted_url)
                    desc_plain = str(item.get("descriptionPlain") or "")
                    if not desc_plain:
                        desc_plain = strip_html(str(item.get("description") or ""))
                    workplace_type = str(item.get("workplaceType") or "").lower()
                    is_remote = (
                        workplace_type == "remote"
                        or "remote" in location.lower()
                        or "remote" in title.lower()
                    )
                    results.append(
                        JobPosting(
                            external_id=str(item.get("id")),
                            source=SourceType.LEVER,
                            company=board.company,
                            title=title,
                            location=location,
                            url=hosted_url,
                            apply_url=apply_url,
                            description=desc_plain,
                            remote=is_remote,
                            metadata={"lever_site": board.site},
                        )
                    )
        finally:
            if close_client:
                await client.aclose()
        return results
