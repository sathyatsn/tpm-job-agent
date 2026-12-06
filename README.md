# TPM Overnight Job Application Agent

An autonomous Python agent built specifically for **Technical Program Manager (TPM)** job searches. It runs overnight across ATS boards, specific company career websites, job aggregators, and major job portals, scores and tailors applications, applies safely within strict guardrails, and delivers a structured morning digest report.

## Features

- **Multi-Portal & Company Website Discovery**
  - **Public ATS APIs**: Greenhouse, Lever, Ashby
  - **Specific Company Career Pages**: Schema.org `JobPosting` JSON-LD extraction + semantic HTML link discovery + embedded ATS auto-detection (Google, Meta, Amazon, Microsoft, Apple, NVIDIA, or any custom URL in `config/targets.yaml`)
  - **Aggregators & Feeds**: Remotive, Adzuna, and custom RSS/Atom feeds
  - **Major Job Portals (Playwright)**: LinkedIn Easy Apply, Indeed, Glassdoor, Wellfound, and YC Work at a Startup
- **TPM-Specialized Matching & Tailoring**
  - Scores postings on TPM title alignment, seniority/exclusions, technical & program management skill overlap, domain fit, location/remote preferences, and salary floor.
  - Generates tailored cover letters and screening answers via any OpenAI-compatible LLM (`LLM_API_KEY`) with a crisp deterministic template fallback.
- **Safety Guardrails**
  - **Dry-run by default** (`tpm-agent run` simulates without submitting until you pass `--live`).
  - **No CAPTCHA/anti-bot bypassing**: If a portal or ATS presents a CAPTCHA, login wall, or unknown required custom questions, the agent pauses cleanly, saves a screenshot, and flags the role under **Needs Your Morning Review** with its pre-tailored cover letter and direct apply link.
  - **SQLite deduplication, company cooldowns (default 30 days), and nightly submission caps**.
- **Morning Report Delivery**
  - Local **HTML dashboard** (`reports/latest.html`) and **Markdown digest** (`reports/latest.md`)
  - **Email** (SMTP / Gmail App Password or Resend API)
  - **Slack** webhook, **Discord** webhook, and **Telegram** bot

## Quick Start

```bash
cd tpm-job-agent
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
playwright install chromium

# Create config/profile.yaml and .env from templates
tpm-agent init
```

1. Edit `config/profile.yaml` with your details, TPM highlights, screening answers, and resume PDF path.
2. Edit `config/targets.yaml` to add/remove target companies, ATS boards, specific company career URLs, and portal settings.
3. Edit `.env` with your notification channels (Email / Slack / Discord / Telegram) and optional `LLM_API_KEY`.
4. (Optional) Save authenticated browser sessions for portals you want to apply through:
   ```bash
   playwright codegen --save-storage=data/sessions/linkedin.json https://www.linkedin.com
   ```

## Usage

```bash
# 1. Safe dry-run (discovers, scores, tailors, and generates reports without submitting)
tpm-agent run

# 2. Live overnight run (submits standard ATS/portal applications, flags CAPTCHAs/custom questions)
tpm-agent run --live

# 3. Generate and send the morning report for the latest run
tpm-agent report

# 4. Run overnight and immediately send the report
tpm-agent run --live --send-report

# 5. View cumulative lifetime stats
tpm-agent status
```

## Scheduling Overnight Runs + Morning Reports

Ready-to-use templates are included in `deploy/`:
- **Cron**: `deploy/crontab.example` (1:00 AM overnight apply, 7:30 AM morning digest)
- **Systemd user timers**: `deploy/systemd/*.service` and `*.timer`
- **GitHub Actions**: `deploy/github-actions-overnight.yml`

## Running Tests

```bash
pytest -v
```
