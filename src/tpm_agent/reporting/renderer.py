from __future__ import annotations

from pathlib import Path

from jinja2 import Template

from tpm_agent.models import ApplicationRecord, ApplicationStatus, RunSummary


HTML_TEMPLATE = Template(
    """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Morning TPM Job Application Report - {{ summary.run_id }}</title>
  <style>
    body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background: #f8fafc; color: #0f172a; margin: 0; padding: 24px; }
    .container { max-width: 960px; margin: 0 auto; background: #ffffff; border-radius: 12px; box-shadow: 0 2px 10px rgba(15, 23, 42, 0.08); overflow: hidden; }
    .header { background: #0f172a; color: #ffffff; padding: 24px 28px; }
    .header h1 { margin: 0 0 6px 0; font-size: 22px; }
    .header p { margin: 0; color: #cbd5e1; font-size: 14px; }
    .badge { display: inline-block; padding: 3px 10px; border-radius: 999px; font-size: 12px; font-weight: 600; }
    .badge-dry { background: #fef3c7; color: #92400e; }
    .badge-live { background: #dcfce7; color: #166534; }
    .stats { display: grid; grid-template-columns: repeat(auto-fit, minmax(140px, 1fr)); gap: 12px; padding: 20px 28px; background: #f1f5f9; }
    .stat-card { background: #ffffff; border-radius: 8px; padding: 14px; border: 1px solid #e2e8f0; }
    .stat-val { font-size: 24px; font-weight: 700; color: #0f172a; }
    .stat-label { font-size: 12px; color: #64748b; text-transform: uppercase; letter-spacing: 0.04em; }
    .section { padding: 22px 28px; border-top: 1px solid #e2e8f0; }
    .section h2 { margin: 0 0 14px 0; font-size: 17px; color: #0f172a; }
    table { width: 100%; border-collapse: collapse; font-size: 13px; }
    th, td { text-align: left; padding: 10px 8px; border-bottom: 1px solid #e2e8f0; vertical-align: top; }
    th { color: #475569; font-weight: 600; background: #f8fafc; }
    a { color: #2563eb; text-decoration: none; }
    a:hover { text-decoration: underline; }
    .score { font-weight: 700; color: #0f766e; }
    .muted { color: #64748b; font-size: 12px; }
    .warn-box { background: #fffbeb; border: 1px solid #fde68a; border-radius: 8px; padding: 12px 16px; margin-bottom: 12px; font-size: 13px; color: #92400e; }
    details { margin-top: 6px; }
    summary { cursor: pointer; color: #2563eb; font-size: 12px; }
    pre { white-space: pre-wrap; background: #f8fafc; padding: 10px; border-radius: 6px; font-size: 12px; border: 1px solid #e2e8f0; }
  </style>
</head>
<body>
  <div class="container">
    <div class="header">
      <h1>Morning TPM Job Application Digest</h1>
      <p>
        Run ID: <strong>{{ summary.run_id }}</strong> &middot;
        Started: {{ summary.started_at.strftime('%Y-%m-%d %H:%M UTC') }} &middot;
        {% if summary.dry_run %}
          <span class="badge badge-dry">DRY RUN</span>
        {% else %}
          <span class="badge badge-live">LIVE</span>
        {% endif %}
      </p>
    </div>

    <div class="stats">
      <div class="stat-card"><div class="stat-val">{{ summary.total_discovered }}</div><div class="stat-label">Discovered</div></div>
      <div class="stat-card"><div class="stat-val">{{ summary.total_qualified }}</div><div class="stat-label">Qualified TPM</div></div>
      <div class="stat-card"><div class="stat-val">{{ summary.submitted_count }}</div><div class="stat-label">Submitted</div></div>
      <div class="stat-card"><div class="stat-val">{{ summary.dry_run_count }}</div><div class="stat-label">Dry-Run Ready</div></div>
      <div class="stat-card"><div class="stat-val">{{ summary.manual_review_count }}</div><div class="stat-label">Manual Review</div></div>
      <div class="stat-card"><div class="stat-val">{{ summary.failed_count }}</div><div class="stat-label">Failed</div></div>
    </div>

    {% if summary.source_errors %}
    <div class="section">
      <h2>Portal &amp; Source Notices</h2>
      {% for src, err in summary.source_errors.items() %}
        <div class="warn-box"><strong>{{ src }}</strong>: {{ err }}</div>
      {% endfor %}
    </div>
    {% endif %}

    {% if submitted_or_dry %}
    <div class="section">
      <h2>{% if summary.dry_run %}Dry-Run Applications (Ready to Submit){% else %}Submitted Applications{% endif %} ({{ submitted_or_dry|length }})</h2>
      <table>
        <thead>
          <tr><th>Company</th><th>Role</th><th>Source</th><th>Score</th><th>Status &amp; Materials</th></tr>
        </thead>
        <tbody>
          {% for r in submitted_or_dry %}
          <tr>
            <td><strong>{{ r.job.company }}</strong><div class="muted">{{ r.job.location }}</div></td>
            <td><a href="{{ r.job.effective_apply_url }}" target="_blank">{{ r.job.title }}</a></td>
            <td>{{ r.job.source.value }}</td>
            <td class="score">{{ r.match.score }}%</td>
            <td>
              <div>{{ r.message }}</div>
              {% if r.tailored_resume_path %}
              <div class="muted">Tailored PDF: <code>{{ r.tailored_resume_path }}</code></div>
              {% endif %}
              {% if r.cover_letter %}
              <details>
                <summary>View tailored cover letter</summary>
                <pre>{{ r.cover_letter }}</pre>
              </details>
              {% endif %}
            </td>
          </tr>
          {% endfor %}
        </tbody>
      </table>
    </div>
    {% endif %}

    {% if manual_review %}
    <div class="section">
      <h2>Needs Your Morning Review ({{ manual_review|length }})</h2>
      <p class="muted">These high-fit TPM roles hit a CAPTCHA, login wall, or custom screening question. Tailored resumes &amp; cover letters are ready below.</p>
      <table>
        <thead>
          <tr><th>Company</th><th>Role</th><th>Blocker</th><th>Score</th><th>Action</th></tr>
        </thead>
        <tbody>
          {% for r in manual_review %}
          <tr>
            <td><strong>{{ r.job.company }}</strong><div class="muted">{{ r.job.location }}</div></td>
            <td><a href="{{ r.job.effective_apply_url }}" target="_blank">{{ r.job.title }}</a></td>
            <td>{{ r.blocker_type or 'review' }}</td>
            <td class="score">{{ r.match.score }}%</td>
            <td>
              <div>{{ r.message }}</div>
              {% if r.tailored_resume_path %}
              <div class="muted">Tailored PDF: <code>{{ r.tailored_resume_path }}</code></div>
              {% endif %}
              {% if r.cover_letter %}
              <details>
                <summary>Copy tailored cover letter</summary>
                <pre>{{ r.cover_letter }}</pre>
              </details>
              {% endif %}
            </td>
          </tr>
          {% endfor %}
        </tbody>
      </table>
    </div>
    {% endif %}

    {% if skipped_or_failed %}
    <div class="section">
      <h2>Skipped / Failed Roles ({{ skipped_or_failed|length }})</h2>
      <table>
        <thead>
          <tr><th>Company</th><th>Role</th><th>Status</th><th>Score</th><th>Reason</th></tr>
        </thead>
        <tbody>
          {% for r in skipped_or_failed[:25] %}
          <tr>
            <td>{{ r.job.company }}</td>
            <td><a href="{{ r.job.url }}" target="_blank">{{ r.job.title }}</a></td>
            <td>{{ r.status.value }}</td>
            <td>{{ r.match.score }}%</td>
            <td class="muted">{{ r.message or (r.match.red_flags | join('; ')) }}</td>
          </tr>
          {% endfor %}
        </tbody>
      </table>
    </div>
    {% endif %}
  </div>
</body>
</html>
"""
)


class ReportRenderer:
    """Renders overnight RunSummary objects into Markdown and HTML morning digests."""

    def __init__(self, report_dir: str | Path = "reports") -> None:
        self.report_dir = Path(report_dir)
        self.report_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _partition(
        records: list[ApplicationRecord],
    ) -> tuple[list[ApplicationRecord], list[ApplicationRecord], list[ApplicationRecord]]:
        submitted_or_dry = [
            r
            for r in records
            if r.status in (ApplicationStatus.SUBMITTED, ApplicationStatus.DRY_RUN)
        ]
        manual_review = [
            r for r in records if r.status == ApplicationStatus.NEEDS_MANUAL_REVIEW
        ]
        skipped_or_failed = [
            r
            for r in records
            if r.status
            not in (
                ApplicationStatus.SUBMITTED,
                ApplicationStatus.DRY_RUN,
                ApplicationStatus.NEEDS_MANUAL_REVIEW,
            )
        ]
        return submitted_or_dry, manual_review, skipped_or_failed

    def render_html(self, summary: RunSummary) -> str:
        submitted_or_dry, manual_review, skipped_or_failed = self._partition(summary.records)
        return HTML_TEMPLATE.render(
            summary=summary,
            submitted_or_dry=submitted_or_dry,
            manual_review=manual_review,
            skipped_or_failed=skipped_or_failed,
        )

    def render_markdown(self, summary: RunSummary) -> str:
        submitted_or_dry, manual_review, skipped_or_failed = self._partition(summary.records)
        mode = "DRY RUN" if summary.dry_run else "LIVE"
        lines = [
            f"# Morning TPM Job Application Report ({mode})",
            "",
            f"- **Run ID:** `{summary.run_id}`",
            f"- **Started:** {summary.started_at.strftime('%Y-%m-%d %H:%M UTC')}",
            f"- **Discovered:** {summary.total_discovered} | **New:** {summary.total_new} | **Qualified TPM:** {summary.total_qualified}",
            f"- **Submitted:** {summary.submitted_count} | **Dry-Run:** {summary.dry_run_count} | **Manual Review:** {summary.manual_review_count} | **Failed:** {summary.failed_count}",
            "",
        ]
        if summary.source_errors:
            lines.append("## Portal & Source Notices")
            for src, err in summary.source_errors.items():
                lines.append(f"- **{src}**: {err}")
            lines.append("")

        if submitted_or_dry:
            heading = (
                "## Dry-Run Applications (Ready)"
                if summary.dry_run
                else "## Submitted Applications"
            )
            lines.append(heading)
            lines.append("| Company | Role | Source | Score | Link |")
            lines.append("|---|---|---|---|---|")
            for r in submitted_or_dry:
                lines.append(
                    f"| {r.job.company} | {r.job.title} | {r.job.source.value} | {r.match.score}% | [Apply/View]({r.job.effective_apply_url}) |"
                )
            lines.append("")

        if manual_review:
            lines.append("## Needs Your Morning Review")
            lines.append("| Company | Role | Blocker | Score | Link |")
            lines.append("|---|---|---|---|---|")
            for r in manual_review:
                lines.append(
                    f"| {r.job.company} | {r.job.title} | {r.blocker_type or 'review'} | {r.match.score}% | [Open]({r.job.effective_apply_url}) |"
                )
            lines.append("")

        if skipped_or_failed:
            lines.append(f"## Skipped / Failed ({len(skipped_or_failed)})")
            for r in skipped_or_failed[:15]:
                reason = r.message or "; ".join(r.match.red_flags)
                lines.append(
                    f"- **{r.job.company} — {r.job.title}** (`{r.status.value}`, {r.match.score}%): {reason}"
                )
            lines.append("")

        return "\n".join(lines)

    def render_pdf(self, summary: RunSummary, pdf_path: Path) -> Path:
        from xml.sax.saxutils import escape

        from reportlab.lib import colors
        from reportlab.lib.pagesizes import LETTER
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import inch
        from reportlab.platypus import HRFlowable, Paragraph, SimpleDocTemplate, Spacer

        submitted_or_dry, manual_review, skipped_or_failed = self._partition(summary.records)
        mode = "DRY RUN" if summary.dry_run else "LIVE"

        doc = SimpleDocTemplate(
            str(pdf_path),
            pagesize=LETTER,
            leftMargin=0.6 * inch,
            rightMargin=0.6 * inch,
            topMargin=0.55 * inch,
            bottomMargin=0.55 * inch,
            title=f"Morning TPM Job Application Report - {summary.run_id}",
        )
        styles = getSampleStyleSheet()
        title_style = ParagraphStyle(
            "ReportTitle",
            parent=styles["Heading1"],
            fontName="Helvetica-Bold",
            fontSize=16,
            textColor=colors.HexColor("#0f172a"),
            spaceAfter=4,
        )
        h2_style = ParagraphStyle(
            "ReportH2",
            parent=styles["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=11.5,
            textColor=colors.HexColor("#0f172a"),
            spaceBefore=10,
            spaceAfter=4,
        )
        body_style = ParagraphStyle(
            "ReportBody",
            parent=styles["Normal"],
            fontName="Helvetica",
            fontSize=9.2,
            leading=12.8,
            textColor=colors.HexColor("#1e293b"),
            spaceAfter=3,
        )

        story = [
            Paragraph(f"Morning TPM Job Application Report ({mode})", title_style),
            Paragraph(
                f"<b>Run ID:</b> {escape(summary.run_id)} &nbsp;|&nbsp; "
                f"<b>Started:</b> {summary.started_at.strftime('%Y-%m-%d %H:%M UTC')}",
                body_style,
            ),
            Paragraph(
                f"<b>Discovered:</b> {summary.total_discovered} &nbsp;|&nbsp; "
                f"<b>New:</b> {summary.total_new} &nbsp;|&nbsp; "
                f"<b>Qualified:</b> {summary.total_qualified} &nbsp;|&nbsp; "
                f"<b>Submitted:</b> {summary.submitted_count} &nbsp;|&nbsp; "
                f"<b>Dry-Run:</b> {summary.dry_run_count} &nbsp;|&nbsp; "
                f"<b>Manual Review:</b> {summary.manual_review_count} &nbsp;|&nbsp; "
                f"<b>Skipped:</b> {summary.skipped_count} &nbsp;|&nbsp; "
                f"<b>Failed:</b> {summary.failed_count}",
                body_style,
            ),
            HRFlowable(width="100%", thickness=0.8, color=colors.HexColor("#cbd5e1")),
            Spacer(1, 6),
        ]

        if submitted_or_dry:
            heading = (
                "Dry-Run Applications (Ready to Submit)"
                if summary.dry_run
                else "Submitted Applications"
            )
            story.append(Paragraph(f"{heading} ({len(submitted_or_dry)})", h2_style))
            for r in submitted_or_dry:
                story.append(
                    Paragraph(
                        f"<b>{escape(r.job.company)}</b> — {escape(r.job.title)} "
                        f"({escape(r.job.location)}) | Source: {escape(r.job.source.value)} | "
                        f"Match: <b>{r.match.score}%</b>",
                        body_style,
                    )
                )
                story.append(Paragraph(f"Apply URL: {escape(r.job.effective_apply_url)}", body_style))
                if r.tailored_resume_path:
                    story.append(
                        Paragraph(
                            f"Tailored Resume PDF: {escape(r.tailored_resume_path)}",
                            body_style,
                        )
                    )
                if r.match.matched_skills:
                    story.append(
                        Paragraph(
                            f"Matched Skills: {escape(', '.join(r.match.matched_skills[:10]))}",
                            body_style,
                        )
                    )
                story.append(Spacer(1, 4))

        if manual_review:
            story.append(Paragraph(f"Needs Manual Review ({len(manual_review)})", h2_style))
            for r in manual_review:
                story.append(
                    Paragraph(
                        f"<b>{escape(r.job.company)}</b> — {escape(r.job.title)} "
                        f"[{escape(r.blocker_type or 'review')}] | Match: {r.match.score}%",
                        body_style,
                    )
                )
                story.append(Paragraph(f"URL: {escape(r.job.effective_apply_url)}", body_style))

        if skipped_or_failed:
            story.append(Paragraph(f"Skipped / Filtered ({len(skipped_or_failed)})", h2_style))
            for r in skipped_or_failed[:15]:
                reason = r.message or "; ".join(r.match.red_flags)
                story.append(
                    Paragraph(
                        f"• <b>{escape(r.job.company)}</b> — {escape(r.job.title)} "
                        f"({escape(r.job.location)}): {escape(reason)}",
                        body_style,
                    )
                )

        doc.build(story)
        return pdf_path

    def save_reports(self, summary: RunSummary) -> tuple[Path, Path]:
        html_path = self.report_dir / f"morning_report_{summary.run_id}.html"
        md_path = self.report_dir / f"morning_report_{summary.run_id}.md"
        pdf_path = self.report_dir / f"morning_report_{summary.run_id}.pdf"
        html_path.write_text(self.render_html(summary), encoding="utf-8")
        md_path.write_text(self.render_markdown(summary), encoding="utf-8")
        self.render_pdf(summary, pdf_path)
        # Also write latest copies for easy opening
        (self.report_dir / "latest.html").write_text(
            html_path.read_text(encoding="utf-8"), encoding="utf-8"
        )
        (self.report_dir / "latest.md").write_text(
            md_path.read_text(encoding="utf-8"), encoding="utf-8"
        )
        (self.report_dir / "latest.pdf").write_bytes(pdf_path.read_bytes())
        return html_path, md_path
