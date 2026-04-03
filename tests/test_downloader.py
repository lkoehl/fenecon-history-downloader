from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fenecon_downloader.downloader import (
    _absolute_portal_url,
    _direct_history_url,
    _is_probably_authenticated,
    _looks_like_login_page,
    _parse_pickdate_label,
)


class FakeCandidate:
    def __init__(self, visible: bool) -> None:
        self._visible = visible

    def is_visible(self) -> bool:
        return self._visible


class FakeLocator:
    def __init__(self, count: int = 0, visible: bool = False, text: str = "") -> None:
        self._count = count
        self._visible = visible
        self._text = text

    def count(self) -> int:
        return self._count

    def nth(self, index: int) -> FakeCandidate:
        if index >= self._count:
            raise IndexError(index)
        return FakeCandidate(self._visible)

    def inner_text(self, timeout: int | None = None) -> str:
        return self._text


class FakePage:
    def __init__(self, locators: dict[str, FakeLocator], body_text: str = "", url: str = "https://portal.fenecon.de/overview", html: str = "") -> None:
        self._locators = dict(locators)
        self._body_text = body_text
        self.url = url
        self._html = html
        self.frames = []

    def locator(self, selector: str) -> FakeLocator:
        if selector == "body":
            return FakeLocator(text=self._body_text)
        return self._locators.get(selector, FakeLocator())

    def content(self) -> str:
        return self._html


class DownloaderStateTests(unittest.TestCase):
    def test_absolute_portal_url_builds_from_relative_href(self) -> None:
        self.assertEqual(
            _absolute_portal_url("https://portal.fenecon.de/overview", "/device/fems64153"),
            "https://portal.fenecon.de/device/fems64153",
        )

    def test_parse_pickdate_label_reads_localized_date(self) -> None:
        self.assertEqual(
            str(_parse_pickdate_label("Heute, 03.04.2026")),
            "2026-04-03",
        )

    def test_hidden_login_dom_does_not_count_as_login_page(self) -> None:
        page = FakePage(
            {
                "overview": FakeLocator(count=1),
                'ion-item[href^="/device/"]': FakeLocator(count=1),
                'input[type="password"]': FakeLocator(count=1, visible=False),
            },
            body_text="FENECON Online-Monitoring Angemeldet als owner ID: fems64153",
        )

        self.assertTrue(_is_probably_authenticated(page))
        self.assertFalse(_looks_like_login_page(page))

    def test_direct_history_url_can_be_inferred_from_overview_state(self) -> None:
        page = FakePage(
            {
                '[href*="/device/"]': FakeLocator(count=0),
            },
            body_text="FENECON Online-Monitoring ID: fems64153 Angemeldet als owner",
            url="https://portal.fenecon.de/overview",
            html='<ion-item href="/device/fems64153"></ion-item>',
        )

        self.assertEqual(
            _direct_history_url(page),
            "https://portal.fenecon.de/device/fems64153/history",
        )

    def test_visible_password_field_without_auth_markers_still_looks_like_login(self) -> None:
        page = FakePage(
            {
                'input[type="password"]': FakeLocator(count=1, visible=True),
            },
            body_text="Login Passwort Anmelden",
        )

        self.assertFalse(_is_probably_authenticated(page))
        self.assertTrue(_looks_like_login_page(page))


if __name__ == "__main__":
    unittest.main()
