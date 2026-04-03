from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date
from pathlib import Path


STATE_FILENAME = ".fenecon_state.json"
BROWSER_STATE_FILENAME = ".fenecon_browser_state.json"


@dataclass(frozen=True)
class SyncState:
    history_backfill_complete: bool = False
    oldest_available_date: date | None = None
    last_successful_date: date | None = None


def state_file_path(export_dir: Path) -> Path:
    return export_dir / STATE_FILENAME


def browser_state_file_path(export_dir: Path) -> Path:
    return export_dir / BROWSER_STATE_FILENAME


def load_sync_state(export_dir: Path) -> SyncState:
    path = state_file_path(export_dir)
    if not path.exists():
        return SyncState()

    raw = json.loads(path.read_text(encoding="utf-8"))
    return SyncState(
        history_backfill_complete=bool(raw.get("history_backfill_complete", False)),
        oldest_available_date=_parse_date(raw.get("oldest_available_date")),
        last_successful_date=_parse_date(raw.get("last_successful_date")),
    )


def save_sync_state(export_dir: Path, state: SyncState) -> None:
    path = state_file_path(export_dir)
    path.write_text(
        json.dumps(
            {
                "history_backfill_complete": state.history_backfill_complete,
                "oldest_available_date": _format_date(state.oldest_available_date),
                "last_successful_date": _format_date(state.last_successful_date),
            },
            indent=2,
            sort_keys=True,
        )
        + "\n",
        encoding="utf-8",
    )


def _parse_date(value: object) -> date | None:
    if not isinstance(value, str) or not value:
        return None
    return date.fromisoformat(value)


def _format_date(value: date | None) -> str | None:
    return value.isoformat() if value else None
