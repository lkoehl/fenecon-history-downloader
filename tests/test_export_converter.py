from pathlib import Path
from tempfile import TemporaryDirectory
import csv
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fenecon_downloader.export_converter import main, parse_export_workbook


SAMPLE_EXPORT = (
    Path(__file__).resolve().parents[1]
    / "exports"
    / "2026"
    / "04"
    / "fenecon_export_2026-04-02_Export-fems64153-02.04.2026.xlsx"
)


class ExportConverterTests(unittest.TestCase):
    def test_parse_export_workbook_extracts_summary_and_timeseries(self) -> None:
        converted = parse_export_workbook(SAMPLE_EXPORT)

        self.assertEqual(converted.summary_row["system_id"], "fems64153")
        self.assertEqual(converted.summary_row["export_period"], "2026-04-02")
        self.assertEqual(converted.summary_row["netzbezug_kwh"], 120)
        self.assertEqual(len(converted.timeseries_rows), 96)
        self.assertEqual(converted.timeseries_rows[0]["timestamp"], "2026-04-02T00:00:00+02:00")
        self.assertEqual(converted.timeseries_rows[0]["netzbezug_w"], 4495)
        self.assertEqual(converted.timeseries_rows[-1]["timestamp"], "2026-04-02T23:45:00+02:00")

    def test_main_creates_summary_timeseries_and_daily_overview(self) -> None:
        with TemporaryDirectory() as tmp:
            output_dir = Path(tmp)

            exit_code = main([str(SAMPLE_EXPORT), "--output-dir", str(output_dir)])

            self.assertEqual(exit_code, 0)

            summary_path = output_dir / f"{SAMPLE_EXPORT.stem}__summary.csv"
            timeseries_path = output_dir / f"{SAMPLE_EXPORT.stem}__timeseries.csv"
            overview_path = output_dir / "daily_overview.csv"

            self.assertTrue(summary_path.exists())
            self.assertTrue(timeseries_path.exists())
            self.assertTrue(overview_path.exists())

            with summary_path.open(newline="", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle, delimiter=";"))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["system_id"], "fems64153")

            with timeseries_path.open(newline="", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle, delimiter=";"))
            self.assertEqual(len(rows), 96)
            self.assertEqual(rows[0]["timestamp"], "2026-04-02T00:00:00+02:00")


if __name__ == "__main__":
    unittest.main()
