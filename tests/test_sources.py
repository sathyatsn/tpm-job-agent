from __future__ import annotations

import httpx
import pytest
import respx

from tpm_agent.config import (
    AshbyBoardTarget,
    CompanyWebsiteTarget,
    GreenhouseBoardTarget,
    LeverBoardTarget,
)
from tpm_agent.models import SourceType
from tpm_agent.sources import (
    AshbySource,
    CompanyCareerWebsiteSource,
    GreenhouseSource,
    LeverSource,
    page_has_bot_gate,
)


@pytest.mark.asyncio
@respx.mock
async def test_greenhouse_lever_ashby_sources() -> None:
    respx.get("https://boards-api.greenhouse.io/v1/boards/stripe/jobs?content=true").mock(
        return_value=httpx.Response(
            200,
            json={
                "jobs": [
                    {
                        "id": 11,
                        "title": "Senior Technical Program Manager, Payments",
                        "location": {"name": "Remote - US"},
                        "absolute_url": "https://boards.greenhouse.io/stripe/jobs/11",
                        "content": "<p>Lead distributed systems and cloud programs.</p>",
                    },
                    {
                        "id": 12,
                        "title": "Account Executive",
                        "location": {"name": "New York"},
                        "absolute_url": "https://boards.greenhouse.io/stripe/jobs/12",
                        "content": "<p>Enterprise sales.</p>",
                    },
                ]
            },
        )
    )
    respx.get("https://api.lever.co/v0/postings/netflix?mode=json").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "id": "lev-1",
                    "text": "Engineering Program Manager, Studio Cloud",
                    "categories": {"location": "Los Gatos, CA"},
                    "hostedUrl": "https://jobs.lever.co/netflix/lev-1",
                    "applyUrl": "https://jobs.lever.co/netflix/lev-1/apply",
                    "descriptionPlain": "Drive cross-functional engineering programs.",
                    "workplaceType": "remote",
                }
            ],
        )
    )
    respx.get("https://api.ashbyhq.com/posting-api/job-board/openai").mock(
        return_value=httpx.Response(
            200,
            json={
                "jobs": [
                    {
                        "id": "ash-99",
                        "title": "Technical Program Manager, Safety Systems",
                        "location": "San Francisco, CA",
                        "jobUrl": "https://jobs.ashbyhq.com/openai/ash-99",
                        "applyUrl": "https://jobs.ashbyhq.com/openai/ash-99/application",
                        "descriptionPlain": "Coordinate AI platform releases.",
                        "isRemote": False,
                    }
                ]
            },
        )
    )

    queries = ["Technical Program Manager", "Engineering Program Manager"]
    gh_jobs = await GreenhouseSource([GreenhouseBoardTarget(company="Stripe", board_token="stripe")]).fetch_jobs(queries)
    lv_jobs = await LeverSource([LeverBoardTarget(company="Netflix", site="netflix")]).fetch_jobs(queries)
    ash_jobs = await AshbySource([AshbyBoardTarget(company="OpenAI", board_name="openai")]).fetch_jobs(queries)

    assert len(gh_jobs) == 1
    assert gh_jobs[0].source == SourceType.GREENHOUSE
    assert gh_jobs[0].remote is True

    assert len(lv_jobs) == 1
    assert lv_jobs[0].source == SourceType.LEVER
    assert lv_jobs[0].apply_url.endswith("/apply")

    assert len(ash_jobs) == 1
    assert ash_jobs[0].source == SourceType.ASHBY


def test_company_career_html_parses_jsonld_and_links() -> None:
    html = """
    <html>
      <head>
        <script type="application/ld+json">
        {
          "@context": "https://schema.org/",
          "@type": "JobPosting",
          "title": "Staff Technical Program Manager, Cloud",
          "description": "<p>Own multi-region Kubernetes architecture delivery.</p>",
          "url": "/careers/jobs/tpm-cloud-1",
          "jobLocationType": "TELECOMMUTE"
        }
        </script>
      </head>
      <body>
        <a href="https://boards.greenhouse.io/exampleco/jobs/555">Senior Technical Program Manager, Security</a>
        <a href="/careers/jobs/designer">Brand Designer</a>
      </body>
    </html>
    """
    src = CompanyCareerWebsiteSource(
        [CompanyWebsiteTarget(company="ExampleCo", url="https://example.com/careers")]
    )
    jobs = src.parse_career_html(
        html=html,
        base_url="https://example.com/careers",
        company="ExampleCo",
        queries=["Technical Program Manager"],
    )
    assert len(jobs) == 2
    assert jobs[0].remote is True
    assert jobs[0].url == "https://example.com/careers/jobs/tpm-cloud-1"
    assert jobs[1].metadata["detected_ats"] == "greenhouse"


def test_bot_gate_detection() -> None:
    assert page_has_bot_gate("Please verify you are human via Cloudflare Turnstile") is True
    assert page_has_bot_gate("Senior Technical Program Manager Application Form") is False
