from __future__ import annotations

import logging
import re
import shutil
import time
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from .config import RuntimeConfig
from .dates import target_date_strings
from .errors import DownloadError, NoDataForDateError, PortalError, TransientPortalError
from .files import build_target_path, ensure_directories
from .state import browser_state_file_path

LOG = logging.getLogger(__name__)


@dataclass(frozen=True)
class DownloadResult:
    target_date: date
    file_path: Path
    duration_seconds: float


class PortalSession:
    def __init__(self, config: RuntimeConfig) -> None:
        self.config = config
        self._playwright_manager = None
        self._playwright = None
        self._browser = None
        self._context = None
        self.page = None
        self._playwright_timeout_error = None
        self._session_state_path = browser_state_file_path(config.export_dir)

    def __enter__(self) -> "PortalSession":
        try:
            from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
            from playwright.sync_api import sync_playwright
        except ModuleNotFoundError as exc:  # pragma: no cover - depends on runtime setup
            raise PortalError(
                "Playwright is not installed. Run 'pip install .' and "
                "'python -m playwright install chromium'."
            ) from exc

        self._playwright_timeout_error = PlaywrightTimeoutError
        self._playwright_manager = sync_playwright()
        self._playwright = self._playwright_manager.start()
        self._browser = self._playwright.chromium.launch(headless=self.config.headless)

        context_kwargs = {"accept_downloads": True}
        if self._session_state_path.exists():
            context_kwargs["storage_state"] = str(self._session_state_path)
        self._context = self._browser.new_context(**context_kwargs)
        self.page = self._context.new_page()
        self.page.set_default_timeout(self.config.login_timeout_seconds * 1000)

        try:
            if self.config.debug_trace:
                self._context.tracing.start(screenshots=True, snapshots=True, sources=True)
            _login(self.page, self.config)
            self._persist_browser_state()
            _open_history(self.page, self.config)
            _select_day_view(self.page, self.config)
            return self
        except self._playwright_timeout_error as exc:
            self._capture_failure("setup")
            raise TransientPortalError(f"Timeout while interacting with portal: {exc}") from exc
        except Exception:
            self._capture_failure("setup")
            raise

    def __exit__(self, exc_type, exc, tb) -> None:
        if self._context is not None and self.config.debug_trace:
            try:
                trace_path = self.config.artifacts_dir / f"trace_{datetime.now().strftime('%Y%m%d_%H%M%S')}.zip"
                self._context.tracing.stop(path=str(trace_path))
                LOG.error("Saved Playwright trace to %s", trace_path)
            except Exception:
                LOG.exception("Failed to save trace")
        if self._context is not None:
            self._context.close()
        if self._browser is not None:
            self._browser.close()
        if self._playwright is not None:
            self._playwright.stop()

    def download_target(self, target: date) -> DownloadResult:
        start = time.monotonic()
        try:
            _set_target_date(self.page, self.config, target)
            saved_path = _download_export(self.page, self.config, target)
            self._persist_browser_state()
        except self._playwright_timeout_error as exc:
            if _history_data_error_message(self.page) is not None:
                self._capture_failure(target.isoformat())
                raise NoDataForDateError(
                    f"No downloadable report is available for {target.isoformat()}: "
                    f"{_history_data_error_message(self.page)}"
                ) from exc
            self._capture_failure(target.isoformat())
            raise TransientPortalError(f"Timeout while interacting with portal: {exc}") from exc
        except Exception:
            self._capture_failure(target.isoformat())
            raise
        duration = time.monotonic() - start
        return DownloadResult(target_date=target, file_path=saved_path, duration_seconds=duration)

    def _capture_failure(self, label: str) -> None:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        suffix = f"{timestamp}_{label}".replace(":", "_")
        screenshot_path = self.config.artifacts_dir / f"error_{suffix}.png"
        html_path = self.config.artifacts_dir / f"error_{suffix}.html"
        trace_path = self.config.artifacts_dir / f"trace_{suffix}.zip"
        _capture_failure(
            self.page,
            screenshot_path,
            html_path,
            self._context,
            trace_path,
            self.config,
        )

    def _persist_browser_state(self) -> None:
        ensure_directories(self.config.export_dir)
        self._context.storage_state(path=str(self._session_state_path))


def run_download(config: RuntimeConfig, target: date) -> DownloadResult:
    ensure_directories(config.export_dir, config.artifacts_dir)
    results = run_download_batch(config, [target])
    return results[0]


def run_download_batch(config: RuntimeConfig, targets: list[date]) -> list[DownloadResult]:
    ensure_directories(config.export_dir, config.artifacts_dir)
    return _run_batch_with_retry(config, targets)


def _run_batch_with_retry(config: RuntimeConfig, targets: list[date]) -> list[DownloadResult]:
    attempts = 2
    for attempt in range(1, attempts + 1):
        try:
            return _run_batch_once(config, targets)
        except TransientPortalError:
            if attempt == attempts:
                raise
            LOG.warning(
                "Transient portal error on attempt %s/%s. Retrying in %s seconds.",
                attempt,
                attempts,
                config.retry_delay_seconds,
            )
            time.sleep(config.retry_delay_seconds)
    raise RuntimeError("unreachable")


def _run_batch_once(config: RuntimeConfig, targets: list[date]) -> list[DownloadResult]:
    results: list[DownloadResult] = []
    with PortalSession(config) as session:
        for target in targets:
            results.append(session.download_target(target))
    return results


def _capture_failure(
    page,
    screenshot_path: Path,
    html_path: Path,
    context,
    trace_path: Path,
    config: RuntimeConfig,
) -> None:
    try:
        page.screenshot(path=str(screenshot_path), full_page=True)
        LOG.error("Saved failure screenshot to %s", screenshot_path)
    except Exception:
        LOG.exception("Failed to save screenshot")
    try:
        html_path.write_text(page.content(), encoding="utf-8")
        LOG.error("Saved failure HTML to %s", html_path)
    except Exception:
        LOG.exception("Failed to save HTML dump")
    if config.debug_trace:
        try:
            context.tracing.stop(path=str(trace_path))
            LOG.error("Saved Playwright trace to %s", trace_path)
        except Exception:
            LOG.exception("Failed to save trace")


def _login(page, config: RuntimeConfig) -> None:
    LOG.info("Opening FENECON portal %s", config.base_url)
    page.goto(config.base_url, wait_until="domcontentloaded")
    _wait_for_interactive_login(page)
    LOG.debug("Current URL after initial load: %s", page.url)
    try:
        LOG.debug("Page title: %s", page.title())
    except Exception:
        LOG.debug("Page title unavailable")

    if _is_probably_authenticated(page):
        LOG.info("No login form detected and portal UI is already present; skipping login")
        return

    _fill_input(
        page,
        config.selectors.email,
        [
            'input[type="email"]',
            'input[name="email"]',
            'input[name="username"]',
            'input[id="username"]',
            'input[autocomplete="username"]',
            'input[placeholder*="mail" i]',
            'input[placeholder*="user" i]',
        ],
        re.compile(r"(e-?mail|mail|benutzer)", re.I),
        config.email,
        "email",
    )
    _fill_input(
        page,
        config.selectors.password,
        [
            'input[type="password"]',
            'input[name="password"]',
            'input[id="password"]',
            'input[autocomplete="current-password"]',
        ],
        re.compile(r"passwort|password", re.I),
        config.password,
        "password",
    )

    clicked = _click_button(
        page,
        config.selectors.submit,
        [
            'ion-button[type="submit"]',
            'button[type="submit"]',
            'input[type="submit"]',
            '[data-testid="login"]',
        ],
        re.compile(r"login|anmelden|sign in", re.I),
        "login submit",
        required=False,
    )
    if not clicked:
        LOG.info("No explicit login button found; trying Enter on password field")

    password_locator = _find_input(
        page,
        config.selectors.password,
        [
            'input[type="password"]',
            'input[name="password"]',
            'input[id="password"]',
            'input[autocomplete="current-password"]',
        ],
        re.compile(r"passwort|password", re.I),
    )
    if password_locator is not None:
        password_locator.press("Enter")
    page.keyboard.press("Enter")

    page.wait_for_load_state("networkidle")
    if _wait_for_authenticated_state(page, timeout_ms=8_000):
        LOG.info("Login successful")
        return
    if _is_probably_authenticated(page):
        LOG.info("Login successful")
        return

    if _looks_like_login_page(page):
        raise PortalError("Login appears to have failed; login form is still visible")
    LOG.info("Login successful")


def _open_history(page, config: RuntimeConfig) -> None:
    page.wait_for_timeout(1_000)
    _open_device_if_needed(page)
    page.wait_for_timeout(750)

    if _click_button(
        page,
        config.selectors.history,
        [
            'ion-segment-button[value="IndexHistory"]',
            '[href*="history" i]',
            '[data-testid*="history" i]',
            '[aria-label*="history" i]',
        ],
        re.compile(r"histor(ie|y)|verlauf", re.I),
        "history navigation",
        required=False,
    ):
        page.wait_for_load_state("networkidle")
        LOG.info("History view opened by click")
        return

    direct_history_url = _direct_history_url(page)
    if direct_history_url is None:
        page.wait_for_timeout(1_500)
        direct_history_url = _direct_history_url(page)
    if direct_history_url is not None:
        LOG.info("History button not usable; navigating directly to %s", direct_history_url)
        page.goto(direct_history_url, wait_until="domcontentloaded")
        page.wait_for_load_state("networkidle")
        LOG.info("History view opened by direct device URL")
        return

    history_url = page.url.replace("/live", "/history")
    if history_url != page.url:
        LOG.info("History button not found; navigating directly to %s", history_url)
        page.goto(history_url, wait_until="domcontentloaded")
        page.wait_for_load_state("networkidle")
        LOG.info("History view opened by direct URL")
        return

    raise PortalError(
        f"Could not open history view from {page.url}. "
        "Set FENECON_HISTORY_SELECTOR or verify the portal layout."
    )


def _select_day_view(page, config: RuntimeConfig) -> None:
    try:
        _click_button(
            page,
            config.selectors.day,
            [
                '[data-testid*="day" i]',
                '[aria-label*="day" i]',
                'button[value="day"]',
            ],
            re.compile(r"^tag$|^day$", re.I),
            "day view",
            required=False,
        )
        LOG.info("Day view selected or already active")
    except PortalError:
        raise


def _set_target_date(page, config: RuntimeConfig, target: date) -> None:
    if _set_target_date_via_pickdate(page, target):
        LOG.info("Target date set to %s via pickdate toolbar", target.isoformat())
        return

    _click_button(
        page,
        config.selectors.date_trigger,
        [
            'pickdate ion-button:not(.button-disabled)',
            '[data-testid*="date" i]',
            '[aria-label*="date" i]',
            'input[type="date"]',
        ],
        re.compile(r"datum|date|zeitraum|period", re.I),
        "date picker",
        required=False,
    )

    iso = target.isoformat()
    if not _fill_optional_input(
        page,
        config.selectors.date_input,
        [
            'input[type="date"]',
            'input[name*="date" i]',
            'input[placeholder*="datum" i]',
            'input[placeholder*="date" i]',
        ],
        re.compile(r"datum|date", re.I),
        iso,
    ):
        raise PortalError(
            "Could not find a date input. Set FENECON_DATE_INPUT_SELECTOR to a working selector."
        )

    _click_button(
        page,
        config.selectors.date_apply,
        [
            'button[type="submit"]',
            '[data-testid*="apply" i]',
            '[aria-label*="apply" i]',
        ],
        re.compile(r"anwenden|übernehmen|apply|ok", re.I),
        "date apply",
        required=False,
    )
    page.keyboard.press("Enter")
    page.wait_for_load_state("networkidle")
    _confirm_target_date_visible(page, target)
    LOG.info("Target date set to %s", target.isoformat())


def _set_target_date_via_pickdate(page, target: date) -> bool:
    date_button = _find_pickdate_center_button(page)
    if date_button is None:
        return False

    current = _parse_pickdate_label(date_button.inner_text())
    if current is None:
        return False

    if current == target:
        return True

    direction = -1 if current > target else 1
    step_button = _find_pickdate_arrow(page, direction)
    if step_button is None:
        return False

    steps = abs((current - target).days)
    for _ in range(steps):
        before = date_button.inner_text().strip()
        step_button.click()
        page.wait_for_timeout(500)
        page.wait_for_load_state("networkidle")
        page.wait_for_function(
            """
            ([selector, previousText]) => {
              const el = document.querySelector(selector);
              return !!el && el.innerText.trim() !== previousText;
            }
            """,
            arg=["pickdate ion-button.pickdate-styles:not(.ion-no-padding)", before],
            timeout=10_000,
        )
        page.wait_for_timeout(250)
        date_button = _find_pickdate_center_button(page)
        if date_button is None:
            return False

    final_text = date_button.inner_text()
    final_date = _parse_pickdate_label(final_text)
    return final_date == target


def _download_export(page, config: RuntimeConfig, target: date) -> Path:
    history_error = _history_data_error_message(page)
    if history_error is not None:
        raise NoDataForDateError(
            f"No downloadable report is available for {target.isoformat()}: {history_error}"
        )

    download_button = _find_button(
        page,
        config.selectors.download,
        [
            'oe-flat-button ion-button',
            'ion-button:has(ion-icon[name="download-outline"])',
            '[download]',
            '[data-testid*="download" i]',
            '[aria-label*="download" i]',
            'button[title*="download" i]',
        ],
        re.compile(r"download|herunterladen|export|bericht|report", re.I),
    )
    if download_button is None:
        raise NoDataForDateError(
            f"No report button is available for {target.isoformat()}. "
            "This usually means there is no historical data for that day."
        )

    with page.expect_download(timeout=config.download_timeout_seconds * 1000) as download_info:
        download_button.click()

    download = download_info.value
    tmp_path = Path(download.path())
    target_path = build_target_path(config.export_dir, target, download.suggested_filename)
    ensure_directories(target_path.parent)
    shutil.copy2(tmp_path, target_path)
    if not target_path.exists() or target_path.stat().st_size == 0:
        raise DownloadError(f"Downloaded file is empty or missing: {target_path}")
    LOG.info("Download successful: %s", target_path)
    return target_path


def _history_data_error_message(page) -> str | None:
    body_text = page.locator("body").inner_text(timeout=3_000)
    match = re.search(
        r"(Fehler beim Abruf der Daten\. Bitte versuchen Sie es später noch einmal\.)",
        body_text,
        re.I,
    )
    if match is not None:
        return match.group(1)
    return None


def _confirm_target_date_visible(page, target: date) -> None:
    rendered = page.locator("body").inner_text(timeout=5_000)
    if any(text in rendered for text in target_date_strings(target)):
        return
    LOG.warning(
        "Could not confirm target date %s in page text. Proceeding anyway.",
        target.isoformat(),
    )


def _looks_like_login_page(page) -> bool:
    if _is_probably_authenticated(page):
        return False
    if _locator_in_any_frame(page, 'input[type="password"]') is not None:
        return True
    body_text = page.locator("body").inner_text(timeout=3_000)
    return bool(re.search(r"login|anmelden|password|passwort", body_text, re.I))


def _is_probably_authenticated(page) -> bool:
    auth_markers = [
        "overview",
        "edge",
        "live",
        'a[href^="/device/"]',
        'ion-item[href^="/device/"]',
        'ion-title:has-text("FENECON Online-Monitoring")',
    ]
    for selector in auth_markers:
        try:
            if page.locator(selector).count() > 0:
                return True
        except Exception:
            continue

    body_text = page.locator("body").inner_text(timeout=3_000)
    return bool(
        re.search(
            r"historie|history|dashboard|live|leistung|verbrauch|online-monitoring|angemeldet als|id:\s*fems",
            body_text,
            re.I,
        )
    )


def _wait_for_authenticated_state(page, timeout_ms: int) -> bool:
    deadline = time.monotonic() + (timeout_ms / 1000)
    while time.monotonic() < deadline:
        if _is_probably_authenticated(page):
            return True
        page.wait_for_timeout(250)
    return _is_probably_authenticated(page)


def _open_device_if_needed(page) -> None:
    if "/device/" in page.url:
        return

    device_href = _find_device_href(page)
    if device_href is None:
        page.wait_for_timeout(1_000)
        device_href = _find_device_href(page)
    if device_href is None:
        return

    target_url = _absolute_portal_url(page.url, device_href)
    if "/settings" in target_url:
        target_url = re.sub(r"/settings(?:/.*)?$", "/live", target_url)
    elif not re.search(r"/(live|history)(?:$|[?#])", target_url):
        target_url = target_url.rstrip("/") + "/live"

    LOG.info("Device overview detected; opening device URL %s", target_url)
    page.goto(target_url, wait_until="domcontentloaded")
    page.wait_for_load_state("networkidle")


def _wait_for_interactive_login(page) -> None:
    page.wait_for_timeout(2_000)
    for _ in range(3):
        if _page_has_any_visible_input(page):
            return
        page.wait_for_load_state("networkidle", timeout=10_000)
        page.wait_for_timeout(1_000)


def _page_has_any_visible_input(page) -> bool:
    selectors = [
        'input[type="email"]',
        'input[type="password"]',
        'input[name="username"]',
        'input[name="email"]',
    ]
    return any(_locator_in_any_frame(page, selector) is not None for selector in selectors)


def _fill_input(page, override: str | None, selectors: list[str], label_pattern, value: str, description: str) -> None:
    if _fill_optional_input(page, override, selectors, label_pattern, value):
        return
    raise PortalError(
        f"Could not find required {description} input field on {page.url}. "
        "Check the saved HTML/screenshot and set the matching selector override in .env if needed."
    )


def _fill_optional_input(page, override: str | None, selectors: list[str], label_pattern, value: str) -> bool:
    locator = _find_input(page, override, selectors, label_pattern)
    if locator is None:
        return False
    locator.click()
    locator.fill("")
    locator.type(value, delay=35)
    locator.dispatch_event("input")
    locator.dispatch_event("change")
    locator.blur()
    return True


def _find_input(page, override: str | None, selectors: list[str], label_pattern):
    if override:
        locator = _locator_in_any_frame(page, override)
        if locator is not None:
            return locator

    for selector in selectors:
        locator = _locator_in_any_frame(page, selector)
        if locator is not None:
            return locator

    for scope in [page, *page.frames]:
        try:
            locator = _first_visible(scope.get_by_label(label_pattern))
            if locator is not None:
                return locator
        except Exception:
            continue
    return None


def _click_button(
    page,
    override: str | None,
    selectors: list[str],
    text_pattern,
    description: str,
    required: bool = True,
) -> bool:
    locator = _find_button(page, override, selectors, text_pattern)
    if locator is None:
        if required:
            raise PortalError(
                f"Could not find {description}. Set the matching selector env var if needed."
            )
        return False
    locator.click()
    return True


def _find_button(page, override: str | None, selectors: list[str], text_pattern):
    if override:
        locator = _locator_in_any_frame(page, override)
        if locator is not None:
            return locator

    for selector in selectors:
        locator = _locator_in_any_frame(page, selector)
        if locator is not None:
            return locator

    for scope in [page, *page.frames]:
        for role in ("button", "link", "tab"):
            try:
                locator = _first_visible(scope.get_by_role(role, name=text_pattern))
                if locator is not None:
                    return locator
            except Exception:
                continue

        try:
            locator = _first_visible(scope.get_by_text(text_pattern))
            if locator is not None:
                return locator
        except Exception:
            continue
    return None


def _locator_in_any_frame(page, selector: str):
    for scope in [page, *page.frames]:
        try:
            locator = _first_visible(scope.locator(selector))
            if locator is not None:
                return locator
        except Exception:
            continue
    return None


def _first_visible(locator):
    try:
        count = locator.count()
    except Exception:
        return None

    for index in range(count):
        candidate = locator.nth(index)
        try:
            if candidate.is_visible():
                return candidate
        except Exception:
            continue

    return None


def _first_enabled(locator):
    try:
        count = locator.count()
    except Exception:
        return None

    for index in range(count):
        candidate = locator.nth(index)
        try:
            if candidate.is_visible() and candidate.is_enabled():
                return candidate
        except Exception:
            continue

    return None


def _find_device_href(page) -> str | None:
    selectors = [
        'ion-item[href^="/device/"]',
        'a[href^="/device/"]',
        '[href*="/device/"]',
    ]
    for scope in [page, *page.frames]:
        for selector in selectors:
            try:
                locator = scope.locator(selector)
                count = locator.count()
            except Exception:
                continue
            for index in range(count):
                try:
                    href = locator.nth(index).get_attribute("href")
                except Exception:
                    continue
                if href and re.search(r"^/device/[^/]+(?:$|/)", href):
                    return href
    return None


def _absolute_portal_url(current_url: str, href: str) -> str:
    if href.startswith("http://") or href.startswith("https://"):
        return href
    if href.startswith("/"):
        match = re.match(r"^(https?://[^/]+)", current_url)
        if match:
            return match.group(1) + href
    return href


def _direct_history_url(page) -> str | None:
    if "/device/" in page.url:
        current = re.sub(r"/(live|history)(?:$|[?#].*)?", "", page.url)
        if current != page.url:
            return current.rstrip("/") + "/history"
        if re.search(r"/device/[^/]+(?:$|[?#])", page.url):
            return page.url.rstrip("/") + "/history"

    device_href = _find_device_href(page)
    if device_href is not None:
        base = _absolute_portal_url(page.url, device_href)
        if "/settings" in base:
            base = re.sub(r"/settings(?:/.*)?$", "", base)
        return base.rstrip("/") + "/history"

    device_id = _find_device_id(page)
    if device_id is None:
        return None

    match = re.match(r"^(https?://[^/]+)", page.url)
    if match is None:
        return None
    return f"{match.group(1)}/device/{device_id}/history"


def _find_device_id(page) -> str | None:
    body_text = page.locator("body").inner_text(timeout=3_000)
    match = re.search(r"\bfems\d+\b", body_text, re.I)
    if match is not None:
        return match.group(0)

    html = page.content()
    match = re.search(r"/device/(fems\d+)", html, re.I)
    if match is not None:
        return match.group(1)
    return None


def _find_pickdate_center_button(page):
    selectors = [
        'pickdate ion-button.pickdate-styles:not(.ion-no-padding)',
        'pickdate ion-button.pickdate-styles.ng-star-inserted',
    ]
    for selector in selectors:
        locator = _locator_in_any_frame(page, selector)
        if locator is not None:
            return locator
    return None


def _find_pickdate_arrow(page, direction: int):
    icon_name = "arrow-back-outline" if direction < 0 else "arrow-forward-outline"
    selectors = [
        f'pickdate ion-button:has(ion-icon[name="{icon_name}"])',
        f'ion-button:has(ion-icon[name="{icon_name}"])',
    ]
    for scope in [page, *page.frames]:
        for selector in selectors:
            try:
                locator = _first_enabled(scope.locator(selector))
                if locator is not None:
                    return locator
            except Exception:
                continue
    return None


def _parse_pickdate_label(raw: str) -> date | None:
    match = re.search(r"\b(\d{2}\.\d{2}\.\d{4})\b", raw)
    if match is None:
        return None
    return datetime.strptime(match.group(1), "%d.%m.%Y").date()
