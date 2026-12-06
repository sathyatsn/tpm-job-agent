from __future__ import annotations

import asyncio
import shutil
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.table import Table

from tpm_agent.config import AppSettings, load_profile, load_targets
from tpm_agent.orchestrator import OvernightOrchestrator
from tpm_agent.storage import Storage

app = typer.Typer(
    name="tpm-agent",
    help="Autonomous overnight Technical Program Manager (TPM) job application agent.",
    no_args_is_help=True,
)
console = Console()


@app.command()
def init(
    force: bool = typer.Option(False, "--force", help="Overwrite existing config/profile.yaml and .env"),
) -> None:
    """Initialize local config/profile.yaml, .env, and data directories."""
    profile_src = Path("config/profile.example.yaml")
    profile_dst = Path("config/profile.yaml")
    env_src = Path(".env.example")
    env_dst = Path(".env")

    Path("data/sessions").mkdir(parents=True, exist_ok=True)
    Path("reports/screenshots").mkdir(parents=True, exist_ok=True)

    if profile_src.exists() and (force or not profile_dst.exists()):
        shutil.copyfile(profile_src, profile_dst)
        console.print(f"[green]Created[/green] {profile_dst} (edit with your details & resume path)")
    else:
        console.print(f"[yellow]Kept existing[/yellow] {profile_dst}")

    if env_src.exists() and (force or not env_dst.exists()):
        shutil.copyfile(env_src, env_dst)
        console.print(f"[green]Created[/green] {env_dst} (configure Email/Slack/Discord/Telegram & LLM key)")
    else:
        console.print(f"[yellow]Kept existing[/yellow] {env_dst}")


@app.command()
def run(
    profile_path: Path = typer.Option(Path("config/profile.yaml"), "--profile", help="Path to candidate profile YAML"),
    targets_path: Path = typer.Option(Path("config/targets.yaml"), "--targets", help="Path to job targets YAML"),
    live: bool = typer.Option(False, "--live", help="Submit real applications (disables dry-run safety mode)"),
    send_report: bool = typer.Option(False, "--send-report", help="Dispatch morning notifications immediately after run"),
    no_portals: bool = typer.Option(False, "--no-portals", help="Skip Playwright major portal scraping (ATS + company sites + aggregators only)"),
    max_apps: Optional[int] = typer.Option(None, "--max-apps", help="Override maximum applications for this run (e.g., --max-apps 1)"),
) -> None:
    """Run the overnight TPM discovery, scoring, tailoring, and application pipeline."""
    if not profile_path.exists():
        fallback = Path("config/profile.example.yaml")
        if fallback.exists():
            console.print(f"[yellow]{profile_path} not found; using {fallback}[/yellow]")
            profile_path = fallback
        else:
            console.print(f"[red]Profile not found: {profile_path}[/red]")
            raise typer.Exit(code=1)

    settings = AppSettings()
    profile = load_profile(profile_path)
    targets = load_targets(targets_path)

    dry_run = False if live else True
    resume_file = Path(profile.candidate.resume_path)
    can_generate_pdf = bool(profile.experience or profile.highlights)
    if not dry_run and not resume_file.exists() and not can_generate_pdf:
        console.print(
            f"[red]No resume source configured:[/red] neither {resume_file} exists nor is "
            "profile.experience/highlights populated in config/profile.yaml."
        )
        raise typer.Exit(code=1)
    if can_generate_pdf:
        console.print(
            "[green]Per-job tailored PDF resume generation enabled[/green] (from config/profile.yaml)."
        )

    orchestrator = OvernightOrchestrator(
        profile=profile,
        targets=targets,
        settings=settings,
        include_portals=not no_portals,
        max_apps_override=max_apps,
    )

    mode_label = "[red bold]LIVE[/red bold]" if not dry_run else "[yellow bold]DRY RUN[/yellow bold]"
    console.print(f"Starting TPM Overnight Job Agent in {mode_label} mode...")
    summary, html_path, md_path, notify_results = asyncio.run(
        orchestrator.run_overnight(dry_run=dry_run, send_report=send_report)
    )

    table = Table(title=f"Run Summary ({summary.run_id})")
    table.add_column("Metric", style="cyan")
    table.add_column("Count", justify="right", style="bold")
    table.add_row("Total Discovered", str(summary.total_discovered))
    table.add_row("New (Deduplicated)", str(summary.total_new))
    table.add_row("Qualified TPM", str(summary.total_qualified))
    table.add_row("Submitted", str(summary.submitted_count))
    table.add_row("Dry-Run Ready", str(summary.dry_run_count))
    table.add_row("Needs Manual Review", str(summary.manual_review_count))
    table.add_row("Skipped", str(summary.skipped_count))
    table.add_row("Failed", str(summary.failed_count))
    console.print(table)

    pdf_report_path = html_path.with_suffix(".pdf")
    console.print(f"[green]HTML Report:[/green] {html_path}")
    console.print(f"[green]Markdown Report:[/green] {md_path}")
    if pdf_report_path.exists():
        console.print(f"[green]PDF Report:[/green] {pdf_report_path}")
    if notify_results:
        console.print(f"[cyan]Notifications:[/cyan] {notify_results}")
    if summary.source_errors:
        console.print(f"[yellow]Source notices:[/yellow] {summary.source_errors}")


@app.command("preview-resume")
def preview_resume(
    company: str = typer.Option("Stripe", "--company", help="Sample target company"),
    title: str = typer.Option("Senior Technical Program Manager, Cloud Infrastructure", "--title", help="Sample target role"),
    profile_path: Path = typer.Option(Path("config/profile.yaml"), "--profile"),
) -> None:
    """Generate a sample tailored PDF resume from your master profile to inspect formatting."""
    from tpm_agent.matching import JobScorer, ResumeBuilder
    from tpm_agent.models import JobPosting, SourceType

    if not profile_path.exists():
        profile_path = Path("config/profile.example.yaml")
    profile = load_profile(profile_path)
    sample_job = JobPosting(
        external_id="preview-1",
        source=SourceType.COMPANY_WEBSITE,
        company=company,
        title=title,
        location="Remote",
        url="https://example.com/careers/preview",
        description=(
            "Lead distributed systems, AWS, Kubernetes, CI/CD, security & compliance, "
            "observability, and cross-functional engineering roadmaps."
        ),
        remote=True,
    )
    match = JobScorer(profile=profile).score(sample_job)
    pdf_path = ResumeBuilder().build_pdf(profile=profile, job=sample_job, match=match)
    console.print(f"[green]Generated tailored preview PDF:[/green] {pdf_path}")


@app.command("test-email")
def test_email() -> None:
    """Send a quick test email using Resend API (no Gmail password needed) or SMTP in .env."""
    from tpm_agent.reporting import MorningNotifier

    settings = AppSettings()
    notifier = MorningNotifier(settings=settings)
    subject = "TPM Job Agent - Morning Report Email Test Successful"
    html_body = (
        "<h2>Morning Report Email Connected</h2>"
        "<p>Your overnight TPM job agent is ready to deliver morning digests to this inbox.</p>"
    )
    text_body = (
        "Morning Report Email Connected. Your overnight TPM job agent is ready to deliver "
        "morning digests to this inbox."
    )

    if settings.resend_api_key and settings.email_from and settings.email_to:
        result = asyncio.run(notifier._send_resend(subject, html_body))
        channel = "Resend API"
    elif settings.smtp_host and settings.smtp_username and settings.smtp_password and settings.email_to:
        result = notifier._send_smtp(subject, html_body, text_body)
        channel = settings.smtp_host
    else:
        console.print(
            "[red]Missing email settings in .env.[/red]\n"
            "Passwordless option (Recommended): set RESEND_API_KEY, EMAIL_FROM (e.g. onboarding@resend.dev), and EMAIL_TO (your Gmail address).\n"
            "Or SMTP option: set SMTP_HOST, SMTP_USERNAME, SMTP_PASSWORD, EMAIL_FROM, and EMAIL_TO."
        )
        raise typer.Exit(code=1)

    if result == "sent":
        console.print(f"[green]Test email sent to {settings.email_to} via {channel}![/green]")
    else:
        console.print(f"[red]Failed to send test email via {channel}:[/red] {result}")
        raise typer.Exit(code=1)


@app.command()
def report(
    run_id: Optional[str] = typer.Option(None, "--run-id", help="Specific run ID (defaults to latest run)"),
    profile_path: Path = typer.Option(Path("config/profile.yaml"), "--profile"),
    targets_path: Path = typer.Option(Path("config/targets.yaml"), "--targets"),
) -> None:
    """Generate and send the morning report for the latest (or specified) overnight run."""
    settings = AppSettings()
    if not profile_path.exists():
        profile_path = Path("config/profile.example.yaml")
    profile = load_profile(profile_path)
    targets = load_targets(targets_path)

    orchestrator = OvernightOrchestrator(
        profile=profile, targets=targets, settings=settings, include_portals=False
    )
    summary, html_path, md_path, notify_results = asyncio.run(
        orchestrator.send_morning_report(run_id=run_id)
    )
    if not summary:
        console.print("[yellow]No runs found in database yet. Run 'tpm-agent run' first.[/yellow]")
        raise typer.Exit(code=1)

    console.print(f"[green]Morning report generated for run {summary.run_id}[/green]")
    console.print(f"HTML: {html_path}")
    console.print(f"Markdown: {md_path}")
    if notify_results:
        console.print(f"[cyan]Notification delivery:[/cyan] {notify_results}")
    else:
        console.print("[yellow]No notification channels configured in .env (local reports saved).[/yellow]")


@app.command()
def daemon(
    tz: str = typer.Option("Asia/Kolkata", "--tz", help="Timezone for overnight window (default: Asia/Kolkata IST)"),
    start_hour: int = typer.Option(1, "--start-hour", help="Overnight window start hour (24h, default: 1 for 1:00 AM)"),
    end_hour: int = typer.Option(6, "--end-hour", help="Overnight window end hour (24h, default: 6 for 6:00 AM)"),
    interval_minutes: int = typer.Option(90, "--interval-minutes", help="Minutes between discovery/apply passes inside window"),
    live: bool = typer.Option(True, "--live/--dry-run", help="Submit live applications during overnight window"),
    include_portals: bool = typer.Option(False, "--portals/--no-portals", help="Include Playwright portal scraping"),
) -> None:
    """Run the persistent 1:00 AM – 6:00 AM overnight scheduler daemon (works with laptop lid shut)."""
    from tpm_agent.scheduler import OvernightScheduler

    scheduler = OvernightScheduler(
        timezone_name=tz,
        window_start_hour=start_hour,
        window_end_hour=end_hour,
        pass_interval_minutes=interval_minutes,
        live=live,
        include_portals=include_portals,
    )
    console.print(
        f"[green bold]Armed Overnight Scheduler[/green bold] for "
        f"{start_hour:02d}:00–{end_hour:02d}:00 {tz} (live={live})"
    )
    asyncio.run(scheduler.run_forever())


@app.command()
def status() -> None:
    """Show cumulative application statistics from the local SQLite database."""
    settings = AppSettings()
    storage = Storage(settings.tpm_agent_db_path)
    stats = storage.get_stats()
    table = Table(title="TPM Job Agent Lifetime Stats")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", justify="right", style="bold")
    for k, v in stats.items():
        table.add_row(k, str(v))
    console.print(table)


if __name__ == "__main__":
    app()
