from __future__ import annotations

import re
from datetime import date
from pathlib import Path

from .errors import DuplicateDownloadError


def ensure_directories(*directories: Path) -> None:
    for directory in directories:
        directory.mkdir(parents=True, exist_ok=True)


def sanitize_filename(name: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", name.strip())
    return cleaned.strip("._") or "download"


def target_directory(export_dir: Path, target: date) -> Path:
    return export_dir / f"{target:%Y}" / f"{target:%m}"


def existing_export_for_date(export_dir: Path, target: date) -> Path | None:
    directory = target_directory(export_dir, target)
    if not directory.exists():
        return None
    matches = sorted(directory.glob(f"fenecon_export_{target.isoformat()}_*"))
    return matches[0] if matches else None


def build_target_path(export_dir: Path, target: date, original_name: str) -> Path:
    existing = existing_export_for_date(export_dir, target)
    if existing is not None:
        raise DuplicateDownloadError(
            f"Export for {target.isoformat()} already exists at {existing}"
        )

    directory = target_directory(export_dir, target)
    safe_name = sanitize_filename(original_name)
    return directory / f"fenecon_export_{target.isoformat()}_{safe_name}"


def list_existing_export_dates(export_dir: Path) -> set[date]:
    dates: set[date] = set()
    for path in export_dir.glob("*/*/fenecon_export_*"):
        match = re.search(r"fenecon_export_(\d{4}-\d{2}-\d{2})_", path.name)
        if match is None:
            continue
        dates.add(date.fromisoformat(match.group(1)))
    return dates
