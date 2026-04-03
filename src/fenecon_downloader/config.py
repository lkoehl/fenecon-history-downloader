from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from .dates import ZonedSchedule
from .errors import ConfigError


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer") from exc


def _running_in_container() -> bool:
    return Path("/.dockerenv").exists()


def _default_data_dir(kind: str) -> str:
    if _running_in_container():
        return f"/data/{kind}"
    return str(Path.cwd() / kind)


@dataclass(frozen=True)
class SelectorConfig:
    email: str | None = None
    password: str | None = None
    submit: str | None = None
    history: str | None = None
    day: str | None = None
    date_trigger: str | None = None
    date_input: str | None = None
    date_apply: str | None = None
    download: str | None = None

    @classmethod
    def from_env(cls) -> "SelectorConfig":
        def value(name: str) -> str | None:
            raw = os.getenv(name, "").strip()
            return raw or None

        return cls(
            email=value("FENECON_EMAIL_SELECTOR"),
            password=value("FENECON_PASSWORD_SELECTOR"),
            submit=value("FENECON_SUBMIT_SELECTOR"),
            history=value("FENECON_HISTORY_SELECTOR"),
            day=value("FENECON_DAY_SELECTOR"),
            date_trigger=value("FENECON_DATE_TRIGGER_SELECTOR"),
            date_input=value("FENECON_DATE_INPUT_SELECTOR"),
            date_apply=value("FENECON_DATE_APPLY_SELECTOR"),
            download=value("FENECON_DOWNLOAD_SELECTOR"),
        )


@dataclass(frozen=True)
class RuntimeConfig:
    email: str
    password: str
    base_url: str
    export_dir: Path
    artifacts_dir: Path
    headless: bool
    login_timeout_seconds: int
    download_timeout_seconds: int
    retry_delay_seconds: int
    debug_trace: bool
    schedule: ZonedSchedule
    selectors: SelectorConfig

    @classmethod
    def from_env(cls) -> "RuntimeConfig":
        email = os.getenv("FENECON_PORTAL_EMAIL", "").strip()
        password = os.getenv("FENECON_PORTAL_PASSWORD", "").strip()
        base_url = os.getenv("FENECON_BASE_URL", "").strip()
        if not email:
            raise ConfigError("FENECON_PORTAL_EMAIL is required")
        if not password:
            raise ConfigError("FENECON_PORTAL_PASSWORD is required")
        if not base_url:
            raise ConfigError("FENECON_BASE_URL is required")

        export_dir = Path(os.getenv("EXPORT_DIR", _default_data_dir("exports"))).expanduser()
        artifacts_dir = Path(os.getenv("ARTIFACTS_DIR", _default_data_dir("artifacts"))).expanduser()
        run_time = os.getenv("RUN_TIME", "04:00").strip() or "04:00"
        timezone = os.getenv("TIMEZONE", "Europe/Berlin").strip() or "Europe/Berlin"

        schedule = ZonedSchedule(timezone=timezone, run_time=run_time)
        try:
            schedule.parse_run_time()
            schedule.zone()
        except Exception as exc:  # pragma: no cover - exact exception type is not portable
            raise ConfigError("RUN_TIME or TIMEZONE is invalid") from exc

        return cls(
            email=email,
            password=password,
            base_url=base_url,
            export_dir=export_dir,
            artifacts_dir=artifacts_dir,
            headless=_env_bool("HEADLESS", True),
            login_timeout_seconds=_env_int("LOGIN_TIMEOUT_SECONDS", 45),
            download_timeout_seconds=_env_int("DOWNLOAD_TIMEOUT_SECONDS", 60),
            retry_delay_seconds=_env_int("RETRY_DELAY_SECONDS", 10),
            debug_trace=_env_bool("FENECON_DEBUG_TRACE", False),
            schedule=schedule,
            selectors=SelectorConfig.from_env(),
        )
