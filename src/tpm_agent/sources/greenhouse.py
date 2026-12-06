from __future__ import annotations

import asyncio
import httpx

from tpm_agent.config import GreenhouseBoardTarget
from tpm_agent.models import JobPosting, SourceType
from tpm_agent.sources.base import JobSource, matches_queries, strip_html


class GreenhouseSource(JobSource):
    """Fetches open roles from public Greenhouse job board JSON APIs."""

    name = "greenhouse"

    def __init__(
        self,
        boards: list[GreenhouseBoardTarget],
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.boards = boards
        self._client = client

    async def fetch_jobs(self, queries: list[str]) -> list[JobPosting]:
        if not self.boards:
            return []

        close_client = self._client is None
        client = self._client or httpx.AsyncClient(timeout=20.0, follow_redirects=True)
        sem = asyncio.Semaphore(8)

        async def _fetch_board(board: GreenhouseBoardTarget) -> list[JobPosting]:
            url = f"https://boards-api.greenhouse.io/v1/boards/{board.board_token}/jobs?content=true"
            async with sem:
                try:
                    resp = await client.get(url)
                    if resp.status_code != 200:
                        return []
                    payload = resp.json()
                except Exception:
                    return []
            board_jobs: list[JobPosting] = []
            for item in payload.get("jobs", []):
                title = str(item.get("title", "")).strip()
                if not title or not matches_queries(title, queries):
                    continue
                location = str((item.get("location") or {}).get("name") or "Unknown")
                abs_url = str(item.get("absolute_url") or "")
                job_id = str(item.get("id"))
                apply_url = (
                    abs_url
                    if "greenhouse.io" in abs_url.lower()
                    else f"https://job-boards.greenhouse.io/embed/job_app?for={board.board_token}&token={job_id}"
                )
                content = strip_html(str(item.get("content") or ""))
                is_remote = "remote" in location.lower() or "remote" in title.lower()
                board_jobs.append(
                    JobPosting(
                        external_id=job_id,
                        source=SourceType.GREENHOUSE,
                        company=board.company,
                        title=title,
                        location=location,
                        url=abs_url,
                        apply_url=apply_url,
                        description=content,
                        remote=is_remote,
                        metadata={"board_token": board.board_token},
                    )
                )
            return board_jobs

        try:
            batches = await asyncio.gather(*[_fetch_board(b) for b in self.boards])
            return [job for batch in batches for job in batch]
        finally:
            if close_client:
                await client.aclose()
