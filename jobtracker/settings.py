"""Immutable settings. Loading never reads tokens or contacts external services."""

import hashlib
import json
import os
from datetime import date
from pathlib import Path
from typing import Literal, Mapping, cast

from pydantic import BaseModel, ConfigDict, field_validator


def workspace_id(backend: str, workbook: Path, spreadsheet_id: str) -> str:
    identity = "sheets:" + spreadsheet_id if backend == "sheets" else str(workbook).casefold()
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16]


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    backend: Literal["xlsx", "sheets"] = "xlsx"
    spreadsheet_id: str = ""
    workbook: Path
    state: Path
    auth: Path
    log: Path
    start_date: str = ""

    @field_validator("start_date")
    @classmethod
    def valid_start_date(cls, value: str) -> str:
        if value and date.fromisoformat(value).isoformat() != value:
            raise ValueError("start_date must use YYYY-MM-DD")
        return value

    @classmethod
    def load(
        cls,
        config_path: Path | None = None,
        *,
        environ: Mapping[str, str] | None = None,
        cwd: Path | None = None,
    ) -> "Settings":
        env = os.environ if environ is None else environ
        cwd = cwd or Path.cwd()
        local = Path(env.get("LOCALAPPDATA", str(Path.home()))) / "job-status-mcp"
        explicit = config_path or (
            Path(env["JOB_STATUS_CONFIG"]) if env.get("JOB_STATUS_CONFIG") else None
        )
        candidates = [explicit] if explicit else [local / "config.json", cwd / "job-status.json"]
        selected = next((path for path in candidates if path and path.exists()), None)
        if explicit and selected is None:
            raise FileNotFoundError("Explicit configuration file does not exist")
        data = json.loads(selected.read_text(encoding="utf-8")) if selected else {}
        if not isinstance(data, dict) or set(data) - set(cls.model_fields):
            raise ValueError("Configuration contains unknown fields or is not a JSON object")
        backend = env.get("JOB_STATUS_BACKEND", data.get("backend", "xlsx"))
        if backend not in ("xlsx", "sheets"):
            raise ValueError("backend must be xlsx or sheets")
        sid = env.get("JOB_STATUS_SPREADSHEET_ID", data.get("spreadsheet_id", ""))

        def path(name: str, key: str, default: Path) -> Path:
            return Path(env.get(name, data.get(key, str(default)))).expanduser().resolve()

        book = path("JOB_STATUS_WORKBOOK", "workbook", cwd / "1- Job search.xlsx")
        state = path("JOB_STATUS_STATE", "state", local / workspace_id(backend, book, sid))
        return cls(
            backend=cast(Literal["xlsx", "sheets"], backend),
            spreadsheet_id=sid,
            workbook=book,
            state=state,
            auth=path("JOB_STATUS_AUTH", "auth", local / "auth"),
            log=path("JOB_STATUS_LOG", "log", state / "logs"),
            start_date=env.get("JOB_STATUS_START_DATE", data.get("start_date", "")),
        )
