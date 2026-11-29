"""New public names and historical launch/configuration compatibility."""

import hashlib
import importlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from jobmailgate.settings import Settings


class NamingCompatibility(unittest.TestCase):
    def test_old_and_new_module_help_use_the_new_brand(self):
        for module in ("jobmailgate", "jobtracker"):
            with self.subTest(module=module):
                result = subprocess.run(
                    [sys.executable, "-m", module, "--help"],
                    capture_output=True,
                    text=True,
                    timeout=20,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn("JobMailGate MCP", result.stdout)
                self.assertIn("usage: jobmailgate", result.stdout)

    def test_legacy_imports_share_modules_and_state(self):
        for suffix in (
            "config",
            "runtime",
            "domain.models",
            "application.discovery",
            "adapters.database",
            "mcp_server",
        ):
            with self.subTest(module=suffix):
                old = importlib.import_module("jobtracker." + suffix)
                new = importlib.import_module("jobmailgate." + suffix)
                self.assertIs(old, new)
                self.assertTrue(new.__spec__.name.startswith("jobmailgate"))

    def test_new_install_uses_branded_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / "jobmailgate.json").write_text('{"backend":"sheets","spreadsheet_id":"demo"}')
            settings = Settings.load(environ={"LOCALAPPDATA": directory}, cwd=root)
            self.assertEqual(settings.spreadsheet_id, "demo")
            self.assertEqual(settings.state.parent, root / "jobmailgate-mcp")
            self.assertEqual(settings.auth, root / "jobmailgate-mcp" / "auth")

    def test_legacy_paths_and_source_identity_are_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            legacy = root / "job-status-mcp"
            legacy.mkdir()
            (legacy / "config.json").write_text('{"backend":"sheets","spreadsheet_id":"demo"}')
            settings = Settings.load(environ={"LOCALAPPDATA": directory}, cwd=root)
            identity = hashlib.sha256(b"sheets:demo").hexdigest()[:16]
            self.assertEqual(settings.state, legacy / identity)
            self.assertEqual(settings.auth, legacy / "auth")
            self.assertFalse(settings.state.exists())

    def test_canonical_environment_overrides_legacy_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            settings = Settings.load(
                environ={
                    "LOCALAPPDATA": directory,
                    "JOBMAILGATE_BACKEND": "xlsx",
                    "JOB_STATUS_BACKEND": "sheets",
                    "JOBMAILGATE_STATE": str(root / "new"),
                    "JOB_STATUS_STATE": str(root / "old"),
                },
                cwd=root,
            )
            self.assertEqual(settings.backend, "xlsx")
            self.assertEqual(settings.state, root / "new")

    def test_legacy_config_file_and_environment_still_work(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            (root / "job-status.json").write_text('{"backend":"sheets","spreadsheet_id":"demo"}')
            settings = Settings.load(
                environ={"LOCALAPPDATA": directory, "JOB_STATUS_START_DATE": "2026-01-01"},
                cwd=root,
            )
            self.assertEqual(settings.spreadsheet_id, "demo")
            self.assertEqual(settings.start_date, "2026-01-01")

    def test_legacy_import_works_first_in_a_fresh_interpreter(self):
        result = subprocess.run(
            [
                sys.executable,
                "-c",
                "import jobtracker.runtime as old; import jobmailgate.runtime as new; "
                "from jobtracker import config; import jobmailgate.config; "
                "assert old is new; assert config is jobmailgate.config",
            ],
            capture_output=True,
            text=True,
            timeout=20,
            env={k: v for k, v in os.environ.items() if not k.startswith("JOBMAILGATE_")},
        )
        self.assertEqual(result.returncode, 0, result.stderr)
