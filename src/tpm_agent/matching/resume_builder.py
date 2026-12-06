from __future__ import annotations

import re
from pathlib import Path
from xml.sax.saxutils import escape

from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from tpm_agent.config import CandidateProfile, EducationItem, ExperienceItem, ProjectItem
from tpm_agent.models import JobPosting, MatchResult


def _tokenize_keywords(text: str) -> set[str]:
    tokens = re.findall(r"[a-z0-9][a-z0-9\+\#\.\-/]{1,}", text.lower())
    stopwords = {
        "the", "and", "for", "with", "that", "this", "from", "will", "have", "your",
        "our", "are", "you", "all", "not", "but", "can", "into", "across", "within",
        "role", "team", "work", "experience", "years", "strong", "ability", "including",
    }
    return {t for t in tokens if len(t) >= 2 and t not in stopwords}


def _slugify(value: str, max_len: int = 28) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", value).strip("_").lower()
    return cleaned[:max_len] or "role"


def _strip_scheme(url: str) -> str:
    return re.sub(r"^https?://(www\.)?", "", url).rstrip("/")


class ResumeBuilder:
    """Generates an ATS-friendly, per-job tailored PDF resume matching the candidate's
    classic single-column layout (Header -> Professional Experience -> Portfolio Project
    -> Education -> Categorized Skills).

    Factuality guarantee:
    - Never fabricates employers, titles, dates, or metrics.
    - Reorders skills and experience bullets by relevance to the target TPM job description.
    """

    def __init__(self, output_dir: str | Path = "reports/resumes") -> None:
        self.output_dir = Path(output_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)

    def prioritize_skills(
        self, profile: CandidateProfile, job: JobPosting, match: MatchResult
    ) -> list[str]:
        all_skills = list(profile.skills_and_domains.core_skills)
        return self._sort_skill_list(all_skills, job, match)

    @staticmethod
    def _sort_skill_list(
        skills: list[str], job: JobPosting, match: MatchResult
    ) -> list[str]:
        matched_low = {s.lower() for s in match.matched_skills}
        job_text = f"{job.title} {job.description}".lower()

        def sort_key(skill: str) -> tuple[int, int, str]:
            s_low = skill.lower()
            is_matched = 0 if (s_low in matched_low or s_low in job_text) else 1
            return (is_matched, skills.index(skill), s_low)

        return sorted(skills, key=sort_key)

    def prioritize_bullets(
        self, bullets: list[str], job_keywords: set[str]
    ) -> list[str]:
        if not job_keywords or len(bullets) <= 1:
            return list(bullets)

        scored: list[tuple[int, int, str]] = []
        for idx, bullet in enumerate(bullets):
            b_tokens = _tokenize_keywords(bullet)
            overlap = len(b_tokens & job_keywords)
            scored.append((-overlap, idx, bullet))
        scored.sort(key=lambda item: (item[0], item[1]))
        return [item[2] for item in scored]

    def build_pdf(
        self,
        profile: CandidateProfile,
        job: JobPosting,
        match: MatchResult,
        custom_summary: str | None = None,
    ) -> Path:
        filename = (
            f"{_slugify(profile.candidate.full_name, 20)}_"
            f"{_slugify(job.company, 20)}_"
            f"{_slugify(job.title, 24)}_"
            f"{job.fingerprint[:8]}.pdf"
        )
        pdf_path = self.output_dir / filename
        job_keywords = _tokenize_keywords(f"{job.title} {job.description}")

        doc = SimpleDocTemplate(
            str(pdf_path),
            pagesize=LETTER,
            leftMargin=0.55 * inch,
            rightMargin=0.55 * inch,
            topMargin=0.45 * inch,
            bottomMargin=0.45 * inch,
            title=f"{profile.candidate.full_name} - {job.title} ({job.company})",
            author=profile.candidate.full_name,
        )
        usable_width = LETTER[0] - 1.1 * inch

        styles = getSampleStyleSheet()
        name_style = ParagraphStyle(
            "CandidateName",
            parent=styles["Heading1"],
            fontName="Helvetica-Bold",
            fontSize=15.5,
            leading=18,
            alignment=TA_CENTER,
            textColor=colors.HexColor("#0f172a"),
            spaceAfter=2,
        )
        contact_style = ParagraphStyle(
            "ContactLine",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=8.8,
            leading=11.5,
            alignment=TA_CENTER,
            textColor=colors.HexColor("#334155"),
            spaceAfter=1,
        )
        section_style = ParagraphStyle(
            "SectionHeading",
            parent=styles["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=10,
            leading=12,
            textColor=colors.HexColor("#0f172a"),
            spaceBefore=7,
            spaceAfter=2,
        )
        left_bold = ParagraphStyle(
            "LeftBold",
            parent=styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=9.4,
            leading=11.5,
            textColor=colors.HexColor("#0f172a"),
        )
        right_bold = ParagraphStyle(
            "RightBold",
            parent=styles["Normal"],
            fontName="Helvetica-Bold",
            fontSize=9.0,
            leading=11.5,
            alignment=TA_RIGHT,
            textColor=colors.HexColor("#1e293b"),
        )
        left_italic = ParagraphStyle(
            "LeftItalic",
            parent=styles["Normal"],
            fontName="Helvetica-Oblique",
            fontSize=9.2,
            leading=11.5,
            textColor=colors.HexColor("#1e293b"),
        )
        right_italic = ParagraphStyle(
            "RightItalic",
            parent=styles["Normal"],
            fontName="Helvetica-Oblique",
            fontSize=8.9,
            leading=11.5,
            alignment=TA_RIGHT,
            textColor=colors.HexColor("#334155"),
        )
        body_style = ParagraphStyle(
            "BodyTextClean",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=8.9,
            leading=11.8,
            textColor=colors.HexColor("#1e293b"),
            spaceAfter=2,
        )
        bullet_style = ParagraphStyle(
            "BulletClean",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=8.8,
            leading=11.5,
            leftIndent=11,
            firstLineIndent=-7,
            textColor=colors.HexColor("#1e293b"),
            spaceAfter=1.8,
        )

        story = []
        c = profile.candidate

        # Centered Header matching Sathya's original resume format
        story.append(Paragraph(escape(c.full_name.upper()), name_style))
        line1_parts = [p for p in [c.location, c.phone, c.email] if p]
        if line1_parts:
            story.append(Paragraph(escape(" | ".join(line1_parts)), contact_style))
        link_parts = [
            _strip_scheme(p)
            for p in [c.linkedin_url, c.github_url, c.portfolio_url]
            if p
        ]
        if link_parts:
            story.append(Paragraph(escape(" | ".join(link_parts)), contact_style))
        story.append(Spacer(1, 3))

        def add_section_header(title: str) -> None:
            story.append(Paragraph(escape(title), section_style))
            story.append(HRFlowable(width="100%", thickness=0.7, color=colors.HexColor("#0f172a")))
            story.append(Spacer(1, 3))

        def two_col_row(left_html: str, right_html: str, l_style, r_style) -> Table:
            tbl = Table(
                [[Paragraph(left_html, l_style), Paragraph(right_html, r_style)]],
                colWidths=[usable_width * 0.72, usable_width * 0.28],
            )
            tbl.setStyle(
                TableStyle(
                    [
                        ("LEFTPADDING", (0, 0), (-1, -1), 0),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                        ("TOPPADDING", (0, 0), (-1, -1), 0),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
                        ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ]
                )
            )
            return tbl

        # 1. PROFESSIONAL EXPERIENCE
        if profile.experience:
            add_section_header("PROFESSIONAL EXPERIENCE")
            for exp in profile.experience:
                self._append_experience(
                    story, exp, job_keywords, two_col_row, left_bold, right_bold, left_italic, right_italic, bullet_style
                )
        elif profile.highlights:
            add_section_header("SELECTED TECHNICAL PROGRAM HIGHLIGHTS")
            for h in self.prioritize_bullets(profile.highlights, job_keywords):
                story.append(Paragraph(f"• {escape(h)}", bullet_style))

        # 2. PORTFOLIO PROJECT(S)
        if profile.projects:
            heading = "PORTFOLIO PROJECT" if len(profile.projects) == 1 else "PORTFOLIO PROJECTS"
            add_section_header(heading)
            for proj in profile.projects:
                self._append_project(
                    story, proj, job_keywords, two_col_row, left_bold, right_italic, bullet_style
                )

        # 3. EDUCATION
        if profile.education:
            add_section_header("EDUCATION")
            for edu in profile.education:
                self._append_education(
                    story, edu, two_col_row, left_bold, right_bold, left_italic, right_italic, body_style
                )

        # 4. SKILLS (Categorized if provided, otherwise flat prioritized list)
        if profile.skills_and_domains.skill_categories:
            add_section_header("SKILLS")
            for cat_name, cat_skills in profile.skills_and_domains.skill_categories.items():
                ordered = self._sort_skill_list(list(cat_skills), job, match)
                story.append(
                    Paragraph(
                        f"<b>{escape(cat_name)}:</b> {escape(', '.join(ordered))}",
                        body_style,
                    )
                )
        elif profile.skills_and_domains.core_skills:
            add_section_header("SKILLS")
            ordered = self.prioritize_skills(profile, job, match)
            story.append(Paragraph(escape(", ".join(ordered)), body_style))

        # 5. Optional Certifications
        if profile.certifications:
            add_section_header("CERTIFICATIONS")
            story.append(Paragraph(escape(" | ".join(profile.certifications)), body_style))

        doc.build(story)
        return pdf_path

    def _append_experience(
        self,
        story: list,
        exp: ExperienceItem,
        job_keywords: set[str],
        two_col_row,
        left_bold,
        right_bold,
        left_italic,
        right_italic,
        bullet_style,
    ) -> None:
        story.append(two_col_row(escape(exp.company.upper()), escape(exp.location), left_bold, right_bold))
        story.append(two_col_row(escape(exp.title), escape(exp.dates), left_italic, right_italic))
        for bullet in self.prioritize_bullets(exp.bullets, job_keywords):
            story.append(Paragraph(f"• {escape(bullet)}", bullet_style))
        story.append(Spacer(1, 3))

    def _append_project(
        self,
        story: list,
        proj: ProjectItem,
        job_keywords: set[str],
        two_col_row,
        left_bold,
        right_italic,
        bullet_style,
    ) -> None:
        left_txt = f"<b>{escape(proj.name)}</b>"
        if proj.tech_stack:
            left_txt += f" | {escape(proj.tech_stack)}"
        story.append(two_col_row(left_txt, escape(proj.link_label), left_bold, right_italic))
        for bullet in self.prioritize_bullets(proj.bullets, job_keywords):
            story.append(Paragraph(f"• {escape(bullet)}", bullet_style))
        story.append(Spacer(1, 2))

    @staticmethod
    def _append_education(
        story: list,
        edu: EducationItem,
        two_col_row,
        left_bold,
        right_bold,
        left_italic,
        right_italic,
        body_style,
    ) -> None:
        story.append(two_col_row(escape(edu.school), escape(edu.location), left_bold, right_bold))
        story.append(two_col_row(escape(edu.degree), escape(edu.dates), left_italic, right_italic))
        if edu.leadership:
            story.append(Paragraph(f"<i>Leadership:</i> {escape(edu.leadership)}", body_style))
        story.append(Spacer(1, 2))
