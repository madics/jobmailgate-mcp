"""Compatibility view of immutable invocation settings; new code injects Application."""

from pathlib import Path
from typing import Any

from .runtime import current
from .settings import workspace_id as workspace_id

ROOT = Path(__file__).resolve().parent.parent
SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
SHEETS_SCOPES = ["https://www.googleapis.com/auth/drive.file"]
_NAMES = {
    "BACKEND": "backend",
    "SPREADSHEET_ID": "spreadsheet_id",
    "WORKBOOK": "workbook",
    "STATE": "state",
    "AUTH": "auth",
    "LOG": "log",
    "START_DATE": "start_date",
}


def __getattr__(name: Any) -> Any:
    if name in _NAMES:
        return getattr(current().settings, _NAMES[name])
    raise AttributeError(name)
