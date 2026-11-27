import ast
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from pydantic import ValidationError

from jobmailgate.runtime import create_application
from jobmailgate.settings import Settings


class Architecture(unittest.TestCase):
    def test_injected_provider_and_clock_are_used(self):
        from jobmailgate import clients, store

        with tempfile.TemporaryDirectory() as directory:
            settings = Settings.load(environ={"LOCALAPPDATA": directory}, cwd=Path(directory))
            sentinel = object()
            now = datetime(2026, 1, 1, tzinfo=timezone.utc)
            app = create_application(
                settings, clock=lambda: now, providers={"gmail": lambda: sentinel}
            )
            with app.scope():
                self.assertIs(
                    clients.get("gmail", lambda: self.fail("unexpected real provider")), sentinel
                )
                self.assertEqual(store.now(), now.isoformat())

    def test_domain_has_no_provider_or_storage_imports(self):
        root = Path(__file__).resolve().parents[1] / "jobmailgate"
        forbidden = (
            "sqlite3",
            "flask",
            "openpyxl",
            "google",
            "jobmailgate.adapters",
            "jobmailgate.application",
        )
        for path in (root / "domain").glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    self.assertFalse((node.module or "").startswith(forbidden), path)

    def test_entrypoints_have_no_sql_or_database_connections(self):
        root = Path(__file__).resolve().parents[1] / "jobmailgate" / "entrypoints"
        for path in root.glob("*.py"):
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("store.connection(", text, path)
            for node in ast.walk(ast.parse(text)):
                if isinstance(node, ast.Constant) and isinstance(node.value, str):
                    self.assertFalse(
                        node.value.startswith(("SELECT ", "INSERT ", "DELETE ", "UPDATE ")), path
                    )

    def test_application_services_do_not_open_connections_or_import_sql(self):
        root = Path(__file__).resolve().parents[1] / "jobmailgate" / "application"
        for path in root.glob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom) and node.module == "jobmailgate.adapters":
                    self.assertNotIn("sql", {alias.name for alias in node.names}, path)
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                    if isinstance(node.func.value, ast.Name) and node.func.value.id == "store":
                        self.assertNotEqual(node.func.attr, "connection", path)

    def test_excel_does_not_import_sheets(self):
        root = Path(__file__).resolve().parents[1] / "jobmailgate" / "adapters"
        for path in root.glob("excel*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.ImportFrom):
                    self.assertFalse(any(alias.name == "sheets" for alias in node.names), path)

    def test_settings_are_immutable_and_scopes_restore(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = Settings.load(environ={"LOCALAPPDATA": directory}, cwd=Path(directory))
            with self.assertRaises(ValidationError):
                settings.backend = "sheets"
            now = datetime(2026, 1, 1, tzinfo=timezone.utc)
            app = create_application(settings, clock=lambda: now)
            from jobmailgate import config

            with app.scope():
                self.assertEqual(config.STATE, settings.state)
                self.assertEqual(app.clock(), now)

    def test_config_precedence_and_missing_explicit_path(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "job-status.json").write_text('{"backend":"sheets","spreadsheet_id":"test"}')
            s = Settings.load(
                environ={"LOCALAPPDATA": directory, "JOB_STATUS_BACKEND": "xlsx"}, cwd=root
            )
            self.assertEqual(s.backend, "xlsx")
            with self.assertRaises(FileNotFoundError):
                Settings.load(root / "missing.json", environ={}, cwd=root)
