from __future__ import annotations

import argparse
import csv
import logging
import re
import sys
import unicodedata
import warnings
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from openpyxl import load_workbook


LOG = logging.getLogger(__name__)

SUMMARY_ROW_FIELD_ORDER = [
    "system_id",
    "export_created_at",
    "export_period",
    "netzbezug_kwh",
    "netzeinspeisung_kwh",
    "erzeugung_kwh",
    "speicher_beladung_kwh",
    "speicher_entladung_kwh",
    "verbrauch_kwh",
    "source_xlsx",
]

TIMESERIES_PREFIX_FIELD_ORDER = [
    "timestamp",
    "date",
    "time",
]

TIMESERIES_KNOWN_FIELD_ORDER = [
    "netzbezug_w",
    "netzeinspeisung_w",
    "erzeugung_w",
    "speicher_beladung_w",
    "speicher_entladung_w",
    "verbrauch_w",
    "ladezustand_prozent",
    "pv1_w",
    "pv2_w",
]

SUMMARY_KEY_FIELD_ALIASES = {
    "nr": "system_id",
    "export_erstellt_am": "export_created_at",
    "export_zeitraum": "export_period",
}

TIMESERIES_HEADER_FIELD_ALIASES = {
    "datum_uhrzeit": "timestamp_raw",
}


@dataclass(slots=True)
class ConvertedExport:
    source_path: Path
    summary_row: dict[str, Any]
    timeseries_rows: list[dict[str, Any]]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Convert FENECON Excel exports into cleaned CSV files",
    )
    parser.add_argument(
        "input_path",
        nargs="?",
        default="exports",
        help="Input .xlsx file or directory containing FENECON exports",
    )
    parser.add_argument(
        "--output-dir",
        default="processed_exports",
        help="Target directory for generated CSV files",
    )
    parser.add_argument(
        "--delimiter",
        default=";",
        help="CSV delimiter to use for generated files",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Overwrite already generated CSV files",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable debug logging",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(levelname)s %(message)s",
    )

    input_path = Path(args.input_path).expanduser().resolve()
    output_dir = Path(args.output_dir).expanduser().resolve()

    try:
        converted_count = convert_exports(
            input_path=input_path,
            output_dir=output_dir,
            delimiter=args.delimiter,
            overwrite=args.overwrite,
        )
    except FileNotFoundError as exc:
        LOG.error("%s", exc)
        return 1
    except ValueError as exc:
        LOG.error("%s", exc)
        return 2

    LOG.info("Generated CSV files for %s export(s) in %s", converted_count, output_dir)
    return 0


def convert_exports(
    input_path: Path,
    output_dir: Path,
    delimiter: str = ";",
    overwrite: bool = False,
) -> int:
    source_paths = discover_input_files(input_path)
    if not source_paths:
        raise FileNotFoundError(f"No .xlsx files found in {input_path}")

    converted_exports: list[ConvertedExport] = []
    for source_path in source_paths:
        LOG.debug("Parsing %s", source_path)
        converted = parse_export_workbook(source_path)
        converted_exports.append(converted)
        write_converted_export(
            converted=converted,
            input_root=input_path,
            output_dir=output_dir,
            delimiter=delimiter,
            overwrite=overwrite,
        )

    write_daily_overview(
        converted_exports=converted_exports,
        output_dir=output_dir,
        delimiter=delimiter,
        overwrite=overwrite,
    )
    return len(converted_exports)


def discover_input_files(input_path: Path) -> list[Path]:
    if input_path.is_file():
        if input_path.suffix.lower() != ".xlsx":
            raise FileNotFoundError(f"Input file is not an .xlsx workbook: {input_path}")
        return [input_path]

    if not input_path.exists():
        raise FileNotFoundError(f"Input path does not exist: {input_path}")

    return sorted(path for path in input_path.rglob("*.xlsx") if path.is_file())


def parse_export_workbook(path: Path) -> ConvertedExport:
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="Workbook contains no default style, apply openpyxl's default",
            category=UserWarning,
        )
        workbook = load_workbook(path, data_only=True)
    try:
        sheet = workbook[workbook.sheetnames[0]]
        rows = [list(row) for row in sheet.iter_rows(values_only=True)]
    finally:
        workbook.close()

    metadata = parse_metadata_rows(rows)
    summary_values = parse_summary_row(rows)
    timeseries_rows = parse_timeseries_rows(rows)

    summary_row = {
        **metadata,
        **summary_values,
        "source_xlsx": str(path),
    }
    return ConvertedExport(source_path=path, summary_row=summary_row, timeseries_rows=timeseries_rows)


def parse_metadata_rows(rows: list[list[Any]]) -> dict[str, Any]:
    metadata: dict[str, Any] = {}
    for row in rows:
        if not row:
            continue
        key = row[0]
        if key in (None, ""):
            continue

        normalized_key = SUMMARY_KEY_FIELD_ALIASES.get(normalize_field_name(str(key)))
        if normalized_key is None:
            continue

        value = first_non_empty_value(row[1:])
        if normalized_key == "export_created_at" and isinstance(value, str):
            parsed = parse_datetime_text(value)
            value = parsed.isoformat() if parsed is not None else value
        elif normalized_key == "export_period" and isinstance(value, str):
            parsed = parse_date_text(value)
            value = parsed.isoformat() if parsed is not None else value

        metadata[normalized_key] = value

    missing = [field for field in ("system_id", "export_created_at", "export_period") if field not in metadata]
    if missing:
        raise ValueError(f"Missing metadata fields in workbook: {', '.join(missing)}")
    return metadata


def parse_summary_row(rows: list[list[Any]]) -> dict[str, Any]:
    header_index = next(
        (index for index, row in enumerate(rows) if "Netzbezug [kWh]" in row and "Verbrauch [kWh]" in row),
        None,
    )
    if header_index is None or header_index + 1 >= len(rows):
        raise ValueError("Could not locate summary section in workbook")

    header_row = rows[header_index]
    value_row = rows[header_index + 1]
    summary: dict[str, Any] = {}
    for index, header in enumerate(header_row):
        if header in (None, ""):
            continue
        normalized = normalize_field_name(str(header))
        if normalized.startswith("bitte_beachten"):
            continue
        summary[normalized] = value_row[index] if index < len(value_row) else None

    required = [
        "netzbezug_kwh",
        "netzeinspeisung_kwh",
        "erzeugung_kwh",
        "speicher_beladung_kwh",
        "speicher_entladung_kwh",
        "verbrauch_kwh",
    ]
    missing = [field for field in required if field not in summary]
    if missing:
        raise ValueError(f"Missing summary fields in workbook: {', '.join(missing)}")
    return summary


def parse_timeseries_rows(rows: list[list[Any]]) -> list[dict[str, Any]]:
    header_index = next(
        (index for index, row in enumerate(rows) if row and row[0] == "Datum / Uhrzeit"),
        None,
    )
    if header_index is None:
        raise ValueError("Could not locate timeseries header row in workbook")

    header_row = rows[header_index]
    columns: list[tuple[int, str]] = []
    for index, header in enumerate(header_row):
        if header in (None, ""):
            continue
        field_name = TIMESERIES_HEADER_FIELD_ALIASES.get(
            normalize_field_name(str(header)),
            normalize_field_name(str(header)),
        )
        columns.append((index, field_name))

    if not columns or columns[0][1] != "timestamp_raw":
        raise ValueError("Unexpected timeseries header layout in workbook")

    timeseries_rows: list[dict[str, Any]] = []
    for row in rows[header_index + 1 :]:
        timestamp_value = row[columns[0][0]] if columns[0][0] < len(row) else None
        if timestamp_value in (None, ""):
            continue

        timestamp_text = str(timestamp_value)
        parsed_timestamp = parse_datetime_text(timestamp_text)
        if parsed_timestamp is None:
            raise ValueError(f"Could not parse timestamp '{timestamp_text}' in workbook")

        converted_row: dict[str, Any] = {
            "timestamp": parsed_timestamp.isoformat(),
            "date": parsed_timestamp.date().isoformat(),
            "time": parsed_timestamp.time().isoformat(),
        }
        for index, field_name in columns[1:]:
            converted_row[field_name] = row[index] if index < len(row) else None
        timeseries_rows.append(converted_row)

    if not timeseries_rows:
        raise ValueError("Workbook does not contain timeseries data rows")
    return timeseries_rows


def parse_datetime_text(value: str) -> datetime | None:
    text = value.strip()
    for candidate in ("%d.%m.%Y %H:%M:%S %z", "%Y-%m-%dT%H:%M:%S%z"):
        try:
            return datetime.strptime(text, candidate)
        except ValueError:
            continue
    return None


def parse_date_text(value: str) -> datetime.date | None:
    text = value.strip()
    for candidate in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, candidate).date()
        except ValueError:
            continue
    return None


def first_non_empty_value(values: list[Any]) -> Any:
    for value in values:
        if value not in (None, ""):
            return value
    return None


def normalize_field_name(label: str) -> str:
    text = unicodedata.normalize("NFKD", label)
    text = text.encode("ascii", "ignore").decode("ascii")
    text = text.lower()
    text = text.replace("%", " prozent ")
    text = re.sub(r"\[(.*?)\]", lambda match: f" {match.group(1)} ", text)
    text = re.sub(r"[^a-z0-9]+", "_", text)
    return text.strip("_")


def write_converted_export(
    converted: ConvertedExport,
    input_root: Path,
    output_dir: Path,
    delimiter: str,
    overwrite: bool,
) -> None:
    target_directory = build_output_directory(
        source_path=converted.source_path,
        input_root=input_root,
        output_dir=output_dir,
    )
    target_directory.mkdir(parents=True, exist_ok=True)

    stem = converted.source_path.stem
    summary_path = target_directory / f"{stem}__summary.csv"
    timeseries_path = target_directory / f"{stem}__timeseries.csv"

    write_csv(
        summary_path,
        [converted.summary_row],
        SUMMARY_ROW_FIELD_ORDER,
        delimiter=delimiter,
        overwrite=overwrite,
    )

    write_csv(
        timeseries_path,
        converted.timeseries_rows,
        TIMESERIES_PREFIX_FIELD_ORDER + TIMESERIES_KNOWN_FIELD_ORDER,
        delimiter=delimiter,
        overwrite=overwrite,
    )


def build_output_directory(source_path: Path, input_root: Path, output_dir: Path) -> Path:
    if input_root.is_file():
        return output_dir
    return output_dir / source_path.relative_to(input_root).parent


def write_daily_overview(
    converted_exports: list[ConvertedExport],
    output_dir: Path,
    delimiter: str,
    overwrite: bool,
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    overview_path = output_dir / "daily_overview.csv"
    ordered_rows = sorted(
        (converted.summary_row for converted in converted_exports),
        key=lambda row: row.get("export_period", ""),
    )
    write_csv(
        overview_path,
        ordered_rows,
        SUMMARY_ROW_FIELD_ORDER,
        delimiter=delimiter,
        overwrite=overwrite,
    )


def write_csv(
    path: Path,
    rows: list[dict[str, Any]],
    preferred_field_order: list[str],
    delimiter: str,
    overwrite: bool,
) -> None:
    if path.exists() and not overwrite:
        raise ValueError(f"Output file already exists, use --overwrite to replace it: {path}")

    fieldnames = ordered_fieldnames(rows, preferred_field_order)
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, delimiter=delimiter)
        writer.writeheader()
        writer.writerows(rows)


def ordered_fieldnames(rows: list[dict[str, Any]], preferred_field_order: list[str]) -> list[str]:
    seen = {field for row in rows for field in row}
    ordered = [field for field in preferred_field_order if field in seen]
    remainder = sorted(seen - set(ordered))
    return ordered + remainder


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
