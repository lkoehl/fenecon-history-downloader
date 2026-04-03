from pathlib import Path
import os
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from fenecon_downloader.config import RuntimeConfig


class ConfigTests(unittest.TestCase):
    def test_local_defaults_use_workspace_directories(self) -> None:
        with patch.dict(
            os.environ,
            {
                "FENECON_PORTAL_EMAIL": "user@example.com",
                "FENECON_PORTAL_PASSWORD": "secret",
                "FENECON_BASE_URL": "https://example.com",
            },
            clear=True,
        ):
            with patch("fenecon_downloader.config._running_in_container", return_value=False):
                config = RuntimeConfig.from_env()

        self.assertEqual(config.export_dir, Path.cwd() / "exports")
        self.assertEqual(config.artifacts_dir, Path.cwd() / "artifacts")


if __name__ == "__main__":
    unittest.main()
