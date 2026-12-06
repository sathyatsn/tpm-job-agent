from __future__ import annotations

import re
from abc import ABC, abstractmethod
from bs4 import BeautifulSoup

from tpm_agent.models import JobPosting


def strip_html(raw: str) -> str:
    if not raw:
        return ""
    soup = BeautifulSoup(raw, "lxml")
    text = soup.get_text(separator=" ", strip=True)
    return re.sub(r"\s+", " ", text).strip()


def matches_queries(title: str, queries: list[str]) -> bool:
    """Fast pre-filter so we only retain postings plausibly related to the target queries."""
    if not queries:
        return True
    title_low = title.lower()
    for q in queries:
        q_low = q.lower().strip()
        if not q_low:
            continue
        if q_low in title_low:
            return True
    # Also catch common TPM abbreviations/variants
    if re.search(r"\btpm\b", title_low):
        return True
    if "program manager" in title_low and any(
        kw in title_low
        for kw in (
            "technical",
            "engineering",
            "infrastructure",
            "platform",
            "cloud",
            "ai",
            "ml",
            "security",
            "data",
            "hardware",
            "software",
            "systems",
        )
    ):
        return True
    return False


class JobSource(ABC):
    """Base interface for all job discovery sources."""

    name: str = "base"

    @abstractmethod
    async def fetch_jobs(self, queries: list[str]) -> list[JobPosting]:
        """Discover job postings matching the given search queries."""
