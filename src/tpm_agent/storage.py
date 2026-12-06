from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from tpm_agent.models import (
    ApplicationRecord,
    ApplicationStatus,
    JobPosting,
    MatchResult,
    RunSummary,
    SourceType,
)
from tpm_agent.security import harden_file_permissions


class Storage:
    """SQLite persistence for runs, jobs, deduplication, and company cooldowns."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()
        harden_file_permissions(self.db_path, 0o600)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS runs (
                    run_id TEXT PRIMARY KEY,
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    dry_run INTEGER NOT NULL,
                    total_discovered INTEGER DEFAULT 0,
                    total_new INTEGER DEFAULT 0,
                    total_qualified INTEGER DEFAULT 0,
                    submitted_count INTEGER DEFAULT 0,
                    dry_run_count INTEGER DEFAULT 0,
                    manual_review_count INTEGER DEFAULT 0,
                    skipped_count INTEGER DEFAULT 0,
                    failed_count INTEGER DEFAULT 0,
                    source_errors_json TEXT DEFAULT '{}'
                );

                CREATE TABLE IF NOT EXISTS applications (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    fingerprint TEXT NOT NULL UNIQUE,
                    external_id TEXT NOT NULL,
                    source TEXT NOT NULL,
                    company TEXT NOT NULL,
                    company_norm TEXT NOT NULL,
                    title TEXT NOT NULL,
                    location TEXT NOT NULL,
                    url TEXT NOT NULL,
                    apply_url TEXT,
                    description TEXT,
                    remote INTEGER DEFAULT 0,
                    salary_min INTEGER,
                    salary_max INTEGER,
                    match_score REAL NOT NULL,
                    match_passed INTEGER NOT NULL,
                    match_reasons_json TEXT DEFAULT '[]',
                    matched_skills_json TEXT DEFAULT '[]',
                    red_flags_json TEXT DEFAULT '[]',
                    status TEXT NOT NULL,
                    message TEXT DEFAULT '',
                    blocker_type TEXT,
                    cover_letter TEXT,
                    tailored_resume_path TEXT,
                    screening_answers_json TEXT DEFAULT '{}',
                    screenshot_path TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    FOREIGN KEY (run_id) REFERENCES runs(run_id)
                );

                CREATE INDEX IF NOT EXISTS idx_apps_run_id ON applications(run_id);
                CREATE INDEX IF NOT EXISTS idx_apps_company_norm ON applications(company_norm);
                CREATE INDEX IF NOT EXISTS idx_apps_status ON applications(status);
                """
            )
            # Backwards-compatible migration for existing databases
            cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(applications)").fetchall()
            }
            if "tailored_resume_path" not in cols:
                conn.execute("ALTER TABLE applications ADD COLUMN tailored_resume_path TEXT")

    def save_run(self, summary: RunSummary) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO runs (
                    run_id, started_at, finished_at, dry_run,
                    total_discovered, total_new, total_qualified,
                    submitted_count, dry_run_count, manual_review_count,
                    skipped_count, failed_count, source_errors_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    finished_at = excluded.finished_at,
                    total_discovered = excluded.total_discovered,
                    total_new = excluded.total_new,
                    total_qualified = excluded.total_qualified,
                    submitted_count = excluded.submitted_count,
                    dry_run_count = excluded.dry_run_count,
                    manual_review_count = excluded.manual_review_count,
                    skipped_count = excluded.skipped_count,
                    failed_count = excluded.failed_count,
                    source_errors_json = excluded.source_errors_json
                """,
                (
                    summary.run_id,
                    summary.started_at.isoformat(),
                    summary.finished_at.isoformat() if summary.finished_at else None,
                    int(summary.dry_run),
                    summary.total_discovered,
                    summary.total_new,
                    summary.total_qualified,
                    summary.submitted_count,
                    summary.dry_run_count,
                    summary.manual_review_count,
                    summary.skipped_count,
                    summary.failed_count,
                    json.dumps(summary.source_errors),
                ),
            )

    def has_seen_fingerprint(self, fingerprint: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM applications
                WHERE fingerprint = ?
                  AND status NOT IN (?, ?)
                LIMIT 1
                """,
                (
                    fingerprint,
                    ApplicationStatus.DRY_RUN.value,
                    ApplicationStatus.SKIPPED_LIMIT.value,
                ),
            ).fetchone()
            return row is not None

    def applied_to_company_recently(self, company: str, days: int) -> bool:
        if days <= 0:
            return False
        cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
        company_norm = " ".join(company.lower().split())
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM applications
                WHERE company_norm = ?
                  AND status = ?
                  AND created_at >= ?
                LIMIT 1
                """,
                (company_norm, ApplicationStatus.SUBMITTED.value, cutoff),
            ).fetchone()
            return row is not None

    def save_application(self, record: ApplicationRecord) -> int:
        company_norm = " ".join(record.job.company.lower().split())
        with self._connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO applications (
                    run_id, fingerprint, external_id, source, company, company_norm,
                    title, location, url, apply_url, description, remote,
                    salary_min, salary_max, match_score, match_passed,
                    match_reasons_json, matched_skills_json, red_flags_json,
                    status, message, blocker_type, cover_letter, tailored_resume_path,
                    screening_answers_json, screenshot_path, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(fingerprint) DO UPDATE SET
                    run_id = excluded.run_id,
                    match_score = excluded.match_score,
                    match_passed = excluded.match_passed,
                    match_reasons_json = excluded.match_reasons_json,
                    matched_skills_json = excluded.matched_skills_json,
                    red_flags_json = excluded.red_flags_json,
                    status = excluded.status,
                    message = excluded.message,
                    blocker_type = excluded.blocker_type,
                    cover_letter = excluded.cover_letter,
                    tailored_resume_path = excluded.tailored_resume_path,
                    screening_answers_json = excluded.screening_answers_json,
                    screenshot_path = excluded.screenshot_path,
                    updated_at = excluded.updated_at
                """,
                (
                    record.run_id,
                    record.fingerprint,
                    record.job.external_id,
                    record.job.source.value,
                    record.job.company,
                    company_norm,
                    record.job.title,
                    record.job.location,
                    record.job.url,
                    record.job.apply_url,
                    record.job.description,
                    int(record.job.remote),
                    record.job.salary_min,
                    record.job.salary_max,
                    record.match.score,
                    int(record.match.passed),
                    json.dumps(record.match.reasons),
                    json.dumps(record.match.matched_skills),
                    json.dumps(record.match.red_flags),
                    record.status.value,
                    record.message,
                    record.blocker_type,
                    record.cover_letter,
                    record.tailored_resume_path,
                    json.dumps(record.screening_answers),
                    record.screenshot_path,
                    record.created_at.isoformat(),
                    record.updated_at.isoformat(),
                ),
            )
            return int(cur.lastrowid or 0)

    def _row_to_record(self, row: sqlite3.Row) -> ApplicationRecord:
        job = JobPosting(
            external_id=row["external_id"],
            source=SourceType(row["source"]),
            company=row["company"],
            title=row["title"],
            location=row["location"],
            url=row["url"],
            apply_url=row["apply_url"],
            description=row["description"] or "",
            remote=bool(row["remote"]),
            salary_min=row["salary_min"],
            salary_max=row["salary_max"],
        )
        match = MatchResult(
            score=row["match_score"],
            passed=bool(row["match_passed"]),
            reasons=json.loads(row["match_reasons_json"] or "[]"),
            matched_skills=json.loads(row["matched_skills_json"] or "[]"),
            red_flags=json.loads(row["red_flags_json"] or "[]"),
        )
        return ApplicationRecord(
            id=row["id"],
            run_id=row["run_id"],
            fingerprint=row["fingerprint"],
            job=job,
            match=match,
            status=ApplicationStatus(row["status"]),
            message=row["message"] or "",
            blocker_type=row["blocker_type"],
            cover_letter=row["cover_letter"],
            tailored_resume_path=row["tailored_resume_path"],
            screening_answers=json.loads(row["screening_answers_json"] or "{}"),
            screenshot_path=row["screenshot_path"],
            created_at=datetime.fromisoformat(row["created_at"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )

    def get_run_summary(self, run_id: str | None = None) -> RunSummary | None:
        with self._connect() as conn:
            if run_id:
                run_row = conn.execute(
                    "SELECT * FROM runs WHERE run_id = ?", (run_id,)
                ).fetchone()
            else:
                run_row = conn.execute(
                    "SELECT * FROM runs ORDER BY started_at DESC LIMIT 1"
                ).fetchone()
            if not run_row:
                return None

            app_rows = conn.execute(
                "SELECT * FROM applications WHERE run_id = ? ORDER BY match_score DESC, id ASC",
                (run_row["run_id"],),
            ).fetchall()

        records = [self._row_to_record(r) for r in app_rows]
        return RunSummary(
            run_id=run_row["run_id"],
            started_at=datetime.fromisoformat(run_row["started_at"]),
            finished_at=(
                datetime.fromisoformat(run_row["finished_at"])
                if run_row["finished_at"]
                else None
            ),
            dry_run=bool(run_row["dry_run"]),
            total_discovered=run_row["total_discovered"],
            total_new=run_row["total_new"],
            total_qualified=run_row["total_qualified"],
            submitted_count=run_row["submitted_count"],
            dry_run_count=run_row["dry_run_count"],
            manual_review_count=run_row["manual_review_count"],
            skipped_count=run_row["skipped_count"],
            failed_count=run_row["failed_count"],
            source_errors=json.loads(run_row["source_errors_json"] or "{}"),
            records=records,
        )

    def get_stats(self) -> dict[str, int]:
        with self._connect() as conn:
            total_runs = conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0]
            rows = conn.execute(
                "SELECT status, COUNT(*) as cnt FROM applications GROUP BY status"
            ).fetchall()
        stats = {"total_runs": total_runs}
        for r in rows:
            stats[r["status"]] = r["cnt"]
        return stats
