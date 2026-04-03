from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fenecon_downloader.errors import DuplicateDownloadError
from fenecon_downloader.files import (
    build_target_path,
    list_existing_export_dates,
    sanitize_filename,
    target_directory,
)


class FileTests(unittest.TestCase):
    def test_sanitize_filename(self) -> None:
        self.assertEqual(sanitize_filename("daily export (1).xlsx"), "daily_export_1_.xlsx")

    def test_target_directory(self) -> None:
        directory = target_directory(Path("/tmp/exports"), date(2026, 4, 2))
        self.assertEqual(str(directory), "/tmp/exports/2026/04")

    def test_duplicate_export_raises(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = date(2026, 4, 2)
            directory = target_directory(root, target)
            directory.mkdir(parents=True)
            (directory / "fenecon_export_2026-04-02_existing.xlsx").write_text("x")
            with self.assertRaises(DuplicateDownloadError):
                build_target_path(root, target, "another.xlsx")

    def test_list_existing_export_dates(self) -> None:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "2026" / "04").mkdir(parents=True)
            (root / "2026" / "04" / "fenecon_export_2026-04-02_a.xlsx").write_text("x")
            (root / "2026" / "04" / "fenecon_export_2026-04-05_b.xlsx").write_text("x")

            self.assertEqual(
                list_existing_export_dates(root),
                {date(2026, 4, 2), date(2026, 4, 5)},
            )


if __name__ == "__main__":
    unittest.main()
