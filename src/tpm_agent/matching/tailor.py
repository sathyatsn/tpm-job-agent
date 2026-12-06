from __future__ import annotations

import httpx

from tpm_agent.config import AppSettings, CandidateProfile
from tpm_agent.matching.resume_builder import ResumeBuilder
from tpm_agent.models import JobPosting, MatchResult, TailoredMaterials


class ApplicationTailor:
    """Generates tailored PDF resumes, cover letters, and screening answers for each TPM role.

    Uses an OpenAI-compatible LLM API when `LLM_API_KEY` is configured, and falls
    back cleanly to a structured, job-specific template otherwise.
    """

    def __init__(
        self,
        profile: CandidateProfile,
        settings: AppSettings,
        client: httpx.AsyncClient | None = None,
        resume_builder: ResumeBuilder | None = None,
    ) -> None:
        self.profile = profile
        self.settings = settings
        self._client = client
        self.resume_builder = resume_builder or ResumeBuilder(
            output_dir=f"{settings.tpm_agent_report_dir}/resumes"
        )

    async def tailor(self, job: JobPosting, match: MatchResult) -> TailoredMaterials:
        base_answers = dict(self.profile.screening_answers)
        base_answers.setdefault(
            "Why do you want to work here?",
            (
                f"I am excited about the {job.title} role at {job.company} because it aligns "
                f"directly with my {self.profile.candidate.years_of_experience}+ years leading "
                "cross-functional technical programs and high-reliability engineering launches."
            ),
        )
        resume_focus = [
            f"Emphasize matched skills: {', '.join(match.matched_skills[:6])}"
            if match.matched_skills
            else "Highlight cross-functional engineering execution, architecture alignment, and risk mitigation.",
            f"Tailor summary toward {job.company}'s {job.title} scope.",
        ]

        tailored_pdf: str | None = None
        if self.profile.experience or self.profile.highlights:
            pdf_path = self.resume_builder.build_pdf(
                profile=self.profile,
                job=job,
                match=match,
            )
            tailored_pdf = str(pdf_path)

        if self.settings.llm_api_key:
            llm_letter = await self._generate_cover_letter_llm(job, match)
            if llm_letter:
                return TailoredMaterials(
                    cover_letter=llm_letter,
                    screening_answers=base_answers,
                    resume_focus_notes=resume_focus,
                    tailored_resume_path=tailored_pdf,
                    generated_by_llm=True,
                )

        return TailoredMaterials(
            cover_letter=self._template_cover_letter(job, match),
            screening_answers=base_answers,
            resume_focus_notes=resume_focus,
            tailored_resume_path=tailored_pdf,
            generated_by_llm=False,
        )

    async def _generate_cover_letter_llm(
        self, job: JobPosting, match: MatchResult
    ) -> str | None:
        url = f"{self.settings.llm_base_url.rstrip('/')}/chat/completions"
        highlights = "\n".join(f"- {h}" for h in self.profile.highlights[:3])
        prompt = (
            f"Write a concise, high-signal cover letter (180-230 words) for {self.profile.candidate.full_name} "
            f"applying to the '{job.title}' position at {job.company}.\n"
            f"Candidate summary: {self.profile.summary}\n"
            f"Key TPM highlights:\n{highlights}\n"
            f"Matched skills: {', '.join(match.matched_skills[:8])}\n"
            f"Job description excerpt: {job.description[:1200]}\n"
            "Tone: executive, technical, concrete, zero fluff."
        )
        close_client = self._client is None
        client = self._client or httpx.AsyncClient(timeout=25.0)
        try:
            resp = await client.post(
                url,
                headers={
                    "Authorization": f"Bearer {self.settings.llm_api_key}",
                    "Content-Type": "application/json",
                },
                json={
                    "model": self.settings.llm_model,
                    "messages": [
                        {
                            "role": "system",
                            "content": "You are an expert Technical Program Management career coach.",
                        },
                        {"role": "user", "content": prompt},
                    ],
                    "temperature": 0.4,
                    "max_tokens": 450,
                },
            )
            if resp.status_code != 200:
                return None
            data = resp.json()
            return data["choices"][0]["message"]["content"].strip()
        except Exception:
            return None
        finally:
            if close_client:
                await client.aclose()

    def _template_cover_letter(self, job: JobPosting, match: MatchResult) -> str:
        c = self.profile.candidate
        skills_str = (
            ", ".join(match.matched_skills[:5])
            if match.matched_skills
            else "cross-functional program delivery, cloud infrastructure, and systems architecture"
        )
        highlights_block = "\n".join(f"• {h}" for h in self.profile.highlights[:3])
        return (
            f"Dear {job.company} Hiring Team,\n\n"
            f"I am writing to express my strong interest in the {job.title} role at {job.company}. "
            f"With {c.years_of_experience}+ years of experience as a Technical Program Manager, "
            f"I specialize in driving complex engineering programs from technical design through "
            f"reliable production launch, with deep strength in {skills_str}.\n\n"
            f"Selected career highlights:\n{highlights_block}\n\n"
            f"I would welcome the opportunity to bring structured execution, clear dependency "
            f"management, and engineering-first program leadership to {job.company}. "
            f"Thank you for your time and consideration.\n\n"
            f"Best regards,\n"
            f"{c.full_name}\n"
            f"{c.email} | {c.linkedin_url}"
        )
