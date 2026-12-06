from __future__ import annotations

import httpx

from tpm_agent.config import AshbyBoardTarget
from tpm_agent.models import JobPosting, SourceType
from tpm_agent.sources.base import JobSource, matches_queries, strip_html


class AshbySource(JobSource):
    """Fetches open roles from public Ashby job board APIs."""

    name = "ashby"

    def __init__(
        self,
        boards: list[AshbyBoardTarget],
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
                url = f"https://api.ashbyhq.com/posting-api/job-board/{board.board_name}"
                try:
                    resp = await client.get(url)
                    if resp.status_code != 200:
                        continue
                    payload = resp.json()
                except Exception:
                    continue
                for item in payload.get("jobs", []):
                    title = str(item.get("title", "")).strip()
                    if not title or not matches_queries(title, queries):
                        continue
                    location = str(item.get("location") or "Unknown")
                    job_url = str(item.get("jobUrl") or "")
                    apply_url = str(item.get("applyUrl") or job_url)
                    desc = str(item.get("descriptionPlain") or "")
                    if not desc:
                        desc = strip_html(str(item.get("descriptionHtml") or ""))
                    is_remote = bool(item.get("isRemote")) or "remote" in location.lower()
                    results.append(
                        JobPosting(
                            external_id=str(item.get("id") or job_url),
                            source=SourceType.ASHBY,
                            company=board.company,
                            title=title,
                            location=location,
                            url=job_url,
                            apply_url=apply_url,
                            description=desc,
                            remote=is_remote,
                            metadata={"ashby_board": board.board_name},
                        )
                    )
        finally:
            if close_client:
                await client.aclose()
        return results
