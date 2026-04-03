from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fenecon_downloader.state import SyncState, load_sync_state, save_sync_state


class StateTests(unittest.TestCase):
    def test_load_missing_state_returns_defaults(self) -> None:
        with TemporaryDirectory() as tmp:
            self.assertEqual(load_sync_state(Path(tmp)), SyncState())

    def test_save_and_load_state_roundtrip(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = SyncState(
                history_backfill_complete=True,
                oldest_available_date=date(2025, 1, 1),
                last_successful_date=date(2026, 4, 2),
            )

            save_sync_state(root, original)

            self.assertEqual(load_sync_state(root), original)


if __name__ == "__main__":
    unittest.main()
