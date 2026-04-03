from datetime import date
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fenecon_downloader.cli import _missing_recent_dates
from fenecon_downloader.state import SyncState


class CliCatchupTests(unittest.TestCase):
    def test_missing_recent_dates_uses_oldest_available_state(self) -> None:
        result = _missing_recent_dates(
            existing_dates={date(2026, 4, 1), date(2026, 4, 3)},
            target=date(2026, 4, 4),
            state=SyncState(
                history_backfill_complete=True,
                oldest_available_date=date(2026, 4, 1),
                last_successful_date=date(2026, 4, 3),
            ),
        )

        self.assertEqual(result, [date(2026, 4, 2), date(2026, 4, 4)])

    def test_missing_recent_dates_is_empty_without_known_exports(self) -> None:
        result = _missing_recent_dates(
            existing_dates=set(),
            target=date(2026, 4, 4),
            state=SyncState(),
        )

        self.assertEqual(result, [])


if __name__ == "__main__":
    unittest.main()
