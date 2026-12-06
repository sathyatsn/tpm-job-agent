from __future__ import annotations

from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from tpm_agent.scheduler import OvernightScheduler


def test_overnight_scheduler_window_ist(tmp_path: Path) -> None:
    sched = OvernightScheduler(
        timezone_name="Asia/Kolkata",
        window_start_hour=1,
        window_end_hour=6,
        status_file=tmp_path / "status.json",
    )
    ist = ZoneInfo("Asia/Kolkata")

    assert sched.is_in_window(datetime(2026, 11, 29, 22, 40, tzinfo=ist)) is False
    assert sched.is_in_window(datetime(2026, 11, 30, 0, 59, tzinfo=ist)) is False
    assert sched.is_in_window(datetime(2026, 11, 30, 1, 0, tzinfo=ist)) is True
    assert sched.is_in_window(datetime(2026, 11, 30, 3, 30, tzinfo=ist)) is True
    assert sched.is_in_window(datetime(2026, 11, 30, 5, 59, tzinfo=ist)) is True
    assert sched.is_in_window(datetime(2026, 11, 30, 6, 0, tzinfo=ist)) is False

    sched.write_status("armed_waiting_for_window", {"passes_completed_tonight": 0})
    assert (tmp_path / "status.json").exists()
