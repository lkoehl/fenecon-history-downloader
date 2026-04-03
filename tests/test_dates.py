from datetime import datetime
from pathlib import Path
import sys
from zoneinfo import ZoneInfo
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fenecon_downloader.dates import ZonedSchedule, target_date_strings


class ZonedScheduleTests(unittest.TestCase):
    def test_target_date_uses_local_timezone(self) -> None:
        schedule = ZonedSchedule(timezone="Europe/Berlin", run_time="04:00")
        now = datetime(2026, 4, 3, 4, 0, tzinfo=ZoneInfo("Europe/Berlin"))
        self.assertEqual(str(schedule.target_date(now)), "2026-04-02")

    def test_next_run_moves_to_next_day_after_cutoff(self) -> None:
        schedule = ZonedSchedule(timezone="Europe/Berlin", run_time="04:00")
        now = datetime(2026, 4, 3, 5, 0, tzinfo=ZoneInfo("Europe/Berlin"))
        self.assertEqual(schedule.next_run_after(now).isoformat(), "2026-04-04T04:00:00+02:00")

    def test_target_date_strings_cover_common_formats(self) -> None:
        result = target_date_strings(datetime(2026, 4, 2, 0, 0).date())
        self.assertIn("2026-04-02", result)
        self.assertIn("02.04.2026", result)


if __name__ == "__main__":
    unittest.main()
