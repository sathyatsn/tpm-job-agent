from __future__ import annotations

from pathlib import Path

from tpm_agent.config import load_profile
from tpm_agent.matching import JobScorer, ResumeBuilder
from tpm_agent.models import JobPosting, SourceType


def test_resume_builder_prioritizes_relevant_skills_and_bullets(tmp_path: Path) -> None:
    profile = load_profile("config/profile.example.yaml")
    builder = ResumeBuilder(output_dir=tmp_path)

    security_job = JobPosting(
        external_id="sec-1",
        source=SourceType.GREENHOUSE,
        company="Cloudflare",
        title="Senior Technical Program Manager, Security & Compliance",
        location="Remote",
        url="https://example.com/jobs/sec-1",
        description="Lead SOC 2 Type II, PCI-DSS compliance, security engineering, and audit readiness.",
        remote=True,
    )
    match = JobScorer(profile=profile).score(security_job)
    pdf_path = builder.build_pdf(profile=profile, job=security_job, match=match)

    assert pdf_path.exists()
    raw_bytes = pdf_path.read_bytes()
    assert raw_bytes.startswith(b"%PDF-")
    assert len(raw_bytes) > 1500

    # Verify matched skills are prioritized to the front
    ordered_skills = builder.prioritize_skills(profile, security_job, match)
    assert ordered_skills[0] == "Security & Compliance"

    # Verify security/compliance bullet rises to top for FinEdge role
    finedge = profile.experience[1]
    reordered = builder.prioritize_bullets(
        finedge.bullets, {"soc", "pci-dss", "compliance", "security", "audit"}
    )
    assert "SOC 2" in reordered[0]
