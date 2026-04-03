from __future__ import annotations

import argparse
import logging
import sys
import time
from datetime import date, datetime, timedelta

from .config import RuntimeConfig
from .dates import date_range
from .downloader import PortalSession, run_download
from .errors import ConfigError, DownloadError, NoDataForDateError, PortalError
from .files import list_existing_export_dates
from .logging_utils import configure_logging
from .state import SyncState, load_sync_state, save_sync_state

LOG = logging.getLogger(__name__)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="FENECON previous-day export downloader")
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging")
    subparsers = parser.add_subparsers(dest="command", required=False)

    download_parser = subparsers.add_parser(
        "download",
        help="Download missing exports or a single explicit date",
    )
    download_parser.add_argument("--verbose", action="store_true", help=argparse.SUPPRESS)
    download_parser.add_argument("--date", dest="target_date", help="Date to download (YYYY-MM-DD)")
    download_parser.add_argument(
        "--headful",
        action="store_true",
        help="Run the browser with UI even when HEADLESS=true",
    )

    schedule_parser = subparsers.add_parser("schedule", help="Run as a daily scheduler")
    schedule_parser.add_argument("--verbose", action="store_true", help=argparse.SUPPRESS)
    schedule_parser.add_argument(
        "--headful",
        action="store_true",
        help="Run the browser with UI even when HEADLESS=true",
    )

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        args.command = "download"
        args.target_date = None
        args.headful = False

    configure_logging(verbose=args.verbose)

    try:
        config = RuntimeConfig.from_env()
        if getattr(args, "headful", False):
            config = RuntimeConfig(
                email=config.email,
                password=config.password,
                base_url=config.base_url,
                export_dir=config.export_dir,
                artifacts_dir=config.artifacts_dir,
                headless=False,
                login_timeout_seconds=config.login_timeout_seconds,
                download_timeout_seconds=config.download_timeout_seconds,
                retry_delay_seconds=config.retry_delay_seconds,
                debug_trace=config.debug_trace,
                schedule=config.schedule,
                selectors=config.selectors,
            )
        if args.command == "schedule":
            return run_scheduler(config)
        if args.target_date:
            return run_single_download(config, args.target_date)
        return run_catchup_download(config)
    except ConfigError as exc:
        LOG.error("%s", exc)
        return 1
    except PortalError as exc:
        LOG.error("%s", exc)
        return 2
    except DownloadError as exc:
        LOG.error("%s", exc)
        return 3


def run_single_download(config: RuntimeConfig, target_date_text: str | None) -> int:
    target = (
        date.fromisoformat(target_date_text)
        if target_date_text
        else config.schedule.target_date()
    )
    LOG.info("Starting download for target date %s", target.isoformat())
    result = run_download(config, target)
    LOG.info(
        "Finished download for %s in %.2fs -> %s",
        result.target_date.isoformat(),
        result.duration_seconds,
        result.file_path,
    )
    return 0


def run_scheduler(config: RuntimeConfig) -> int:
    schedule = config.schedule
    LOG.info(
        "Scheduler started for %s at %s",
        schedule.timezone,
        schedule.run_time,
    )
    while True:
        now = datetime.now(schedule.zone())
        next_run = schedule.next_run_after(now)
        sleep_seconds = max((next_run - now).total_seconds(), 1)
        LOG.info("Next run at %s", next_run.isoformat())
        time.sleep(sleep_seconds)
        exit_code = run_catchup_download(config)
        if exit_code != 0:
            return exit_code


def run_catchup_download(config: RuntimeConfig) -> int:
    target = config.schedule.target_date()
    state = load_sync_state(config.export_dir)
    existing_dates = list_existing_export_dates(config.export_dir)

    LOG.info("Starting catch-up download up to target date %s", target.isoformat())
    missing_recent_dates = _missing_recent_dates(existing_dates, target, state)
    needs_history_backfill = not state.history_backfill_complete
    if not missing_recent_dates and not needs_history_backfill:
        save_sync_state(config.export_dir, state)
        LOG.info("Catch-up complete; no pending historical backfill remains")
        return 0

    with PortalSession(config) as session:
        if missing_recent_dates:
            LOG.info(
                "Downloading %s missing day(s) in known range: %s -> %s",
                len(missing_recent_dates),
                missing_recent_dates[0].isoformat(),
                missing_recent_dates[-1].isoformat(),
            )
            ordered_recent_dates = sorted(missing_recent_dates, reverse=True)
            for pending_date in ordered_recent_dates:
                result = session.download_target(pending_date)
                _log_result(result)
                state = _record_result(result, existing_dates, state, config)

        if state.history_backfill_complete:
            save_sync_state(config.export_dir, state)
            LOG.info("Catch-up complete; no pending historical backfill remains")
            return 0

        oldest_known = min(existing_dates) if existing_dates else target + timedelta(days=1)
        probe_date = oldest_known - timedelta(days=1)
        historical_downloads = 0

        while True:
            if probe_date in existing_dates:
                probe_date -= timedelta(days=1)
                continue

            LOG.info("Backfilling historical date %s", probe_date.isoformat())
            try:
                result = session.download_target(probe_date)
                _log_result(result)
                state = _record_result(result, existing_dates, state, config)
                historical_downloads += 1
                probe_date -= timedelta(days=1)
            except NoDataForDateError:
                state = SyncState(
                    history_backfill_complete=True,
                    oldest_available_date=min(existing_dates) if existing_dates else None,
                    last_successful_date=state.last_successful_date,
                )
                save_sync_state(config.export_dir, state)
                if historical_downloads == 0:
                    LOG.info("Historical backfill boundary reached immediately before %s", oldest_known.isoformat())
                else:
                    LOG.info(
                        "Historical backfill complete after %s additional day(s); oldest available date is %s",
                        historical_downloads,
                        state.oldest_available_date.isoformat() if state.oldest_available_date else "unknown",
                    )
                return 0


def _missing_recent_dates(
    existing_dates: set[date],
    target: date,
    state: SyncState,
) -> list[date]:
    if not existing_dates:
        return []

    if state.oldest_available_date is not None:
        start = state.oldest_available_date
    else:
        start = min(existing_dates)

    return [candidate for candidate in date_range(start, target) if candidate not in existing_dates]


def _record_result(
    result,
    existing_dates: set[date],
    state: SyncState,
    config: RuntimeConfig,
) -> SyncState:
    existing_dates.add(result.target_date)
    updated_state = SyncState(
        history_backfill_complete=state.history_backfill_complete,
        oldest_available_date=min(existing_dates) if existing_dates else result.target_date,
        last_successful_date=max(existing_dates) if existing_dates else result.target_date,
    )
    save_sync_state(config.export_dir, updated_state)
    return updated_state


def _log_result(result) -> None:
    LOG.info(
        "Finished download for %s in %.2fs -> %s",
        result.target_date.isoformat(),
        result.duration_seconds,
        result.file_path,
    )


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
