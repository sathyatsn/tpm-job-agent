from __future__ import annotations

import asyncio
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from tpm_agent.config import AppSettings, load_profile, load_targets
from tpm_agent.orchestrator import OvernightOrchestrator


class OvernightScheduler:
    """Persistent timezone-aware scheduler that runs the TPM job agent inside an overnight
    window (default: 01:00 AM – 06:00 AM Asia/Kolkata IST) on the remote cloud VM while
    the user's laptop lid is shut.
    """

    def __init__(
        self,
        profile_path: str | Path = "config/profile.yaml",
        targets_path: str | Path = "config/targets.yaml",
        timezone_name: str = "Asia/Kolkata",
        window_start_hour: int = 1,
        window_end_hour: int = 6,
        pass_interval_minutes: int = 90,
        live: bool = True,
        include_portals: bool = False,
        status_file: str | Path = "data/scheduler_status.json",
    ) -> None:
        self.profile_path = Path(profile_path)
        self.targets_path = Path(targets_path)
        self.tz = ZoneInfo(timezone_name)
        self.timezone_name = timezone_name
        self.window_start_hour = window_start_hour
        self.window_end_hour = window_end_hour
        self.pass_interval_minutes = pass_interval_minutes
        self.live = live
        self.include_portals = include_portals
        self.status_file = Path(status_file)
        self.status_file.parent.mkdir(parents=True, exist_ok=True)

    def now_local(self) -> datetime:
        return datetime.now(self.tz)

    def is_in_window(self, dt: datetime | None = None) -> bool:
        current = dt or self.now_local()
        if self.window_start_hour < self.window_end_hour:
            return self.window_start_hour <= current.hour < self.window_end_hour
        return current.hour >= self.window_start_hour or current.hour < self.window_end_hour

    def write_status(self, state: str, details: dict) -> None:
        payload = {
            "state": state,
            "timezone": self.timezone_name,
            "window": f"{self.window_start_hour:02d}:00 - {self.window_end_hour:02d}:00",
            "live": self.live,
            "updated_at_local": self.now_local().isoformat(),
            **details,
        }
        self.status_file.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    async def execute_single_pass(self, send_report: bool = False) -> dict:
        settings = AppSettings()
        profile = load_profile(self.profile_path)
        targets = load_targets(self.targets_path)
        orchestrator = OvernightOrchestrator(
            profile=profile,
            targets=targets,
            settings=settings,
            include_portals=self.include_portals,
        )
        summary, html_path, md_path, notify_results = await orchestrator.run_overnight(
            dry_run=not self.live,
            send_report=send_report,
        )
        return {
            "run_id": summary.run_id,
            "discovered": summary.total_discovered,
            "new": summary.total_new,
            "qualified": summary.total_qualified,
            "submitted": summary.submitted_count,
            "manual_review": summary.manual_review_count,
            "skipped": summary.skipped_count,
            "html_report": str(html_path),
            "pdf_report": str(html_path.with_suffix(".pdf")),
            "notifications": notify_results,
        }

    async def run_forever(self) -> None:
        completed_nights: set[str] = set()
        passes_tonight: list[dict] = []
        active_night_key: str | None = None

        self.write_status(
            "armed_waiting_for_window",
            {
                "message": (
                    f"Armed for {self.window_start_hour:02d}:00–{self.window_end_hour:02d}:00 "
                    f"{self.timezone_name}. Laptop lid can stay shut."
                ),
                "passes_completed_tonight": 0,
            },
        )
        print(
            f"[{self.now_local().isoformat()}] Scheduler armed for "
            f"{self.window_start_hour:02d}:00-{self.window_end_hour:02d}:00 {self.timezone_name} (live={self.live})",
            flush=True,
        )

        while True:
            now = self.now_local()
            night_key = now.strftime("%Y-%m-%d")

            if self.is_in_window(now):
                if active_night_key != night_key:
                    active_night_key = night_key
                    passes_tonight = []

                print(
                    f"[{now.isoformat()}] Starting overnight pass #{len(passes_tonight) + 1} for {night_key}...",
                    flush=True,
                )
                self.write_status(
                    "running_overnight_pass",
                    {
                        "night": night_key,
                        "pass_number": len(passes_tonight) + 1,
                    },
                )
                try:
                    result = await self.execute_single_pass(send_report=False)
                    passes_tonight.append(result)
                    print(
                        f"[{self.now_local().isoformat()}] Pass #{len(passes_tonight)} finished: {result}",
                        flush=True,
                    )
                    self.write_status(
                        "sleeping_between_passes",
                        {
                            "night": night_key,
                            "passes_completed_tonight": len(passes_tonight),
                            "latest_pass": result,
                        },
                    )
                except Exception as exc:
                    print(f"[{self.now_local().isoformat()}] Pass error: {exc}", flush=True)
                    self.write_status("pass_error", {"error": str(exc)})

                # Sleep until next pass or until window ends (6:00 AM IST)
                for _ in range(self.pass_interval_minutes * 2):
                    await asyncio.sleep(30)
                    if not self.is_in_window():
                        break
            else:
                # Immediately after 06:00 AM IST, finalize and dispatch the morning report once per night
                if (
                    active_night_key == night_key
                    and night_key not in completed_nights
                    and now.hour >= self.window_end_hour
                ):
                    print(
                        f"[{now.isoformat()}] 06:00 AM window complete — generating & sending morning report...",
                        flush=True,
                    )
                    settings = AppSettings()
                    profile = load_profile(self.profile_path)
                    targets = load_targets(self.targets_path)
                    orchestrator = OvernightOrchestrator(
                        profile=profile,
                        targets=targets,
                        settings=settings,
                        include_portals=False,
                    )
                    summary, html_path, md_path, notify_results = (
                        await orchestrator.send_morning_report()
                    )
                    completed_nights.add(night_key)
                    self.write_status(
                        "morning_report_dispatched",
                        {
                            "night": night_key,
                            "passes_completed_tonight": len(passes_tonight),
                            "passes": passes_tonight,
                            "latest_run_id": summary.run_id if summary else None,
                            "pdf_report": str(html_path.with_suffix(".pdf")) if html_path else None,
                            "html_report": str(html_path) if html_path else None,
                            "notifications": notify_results,
                        },
                    )
                    print(
                        f"[{self.now_local().isoformat()}] Morning report ready: {html_path}",
                        flush=True,
                    )

                await asyncio.sleep(30)
