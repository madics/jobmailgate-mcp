"""Read only the metadata recorded for completed MCP calls."""

import json
import re
import sqlite3
from typing import Any

from pydantic import ValidationError

from jobmailgate import config
from jobmailgate.adapters.database import SCHEMA_VERSION
from jobmailgate.domain.errors import ResourceNotFoundError
from jobmailgate.domain.models import Trace


def lookup(trace_id: str) -> dict[str, Any]:
    if not re.fullmatch(r"[0-9a-f]{32}", trace_id):
        raise ValueError("Expected a 32-character hexadecimal trace ID.")
    try:
        with (config.LOG / "audit.jsonl").open(encoding="utf-8") as log:
            for line in log:
                if trace_id not in line:
                    continue
                try:
                    row = json.loads(line)
                    if (
                        not isinstance(row, dict)
                        or row.get("event") != "mcp_tool_completed"
                        or row.get("trace_id") != trace_id
                    ):
                        continue
                    trace = Trace.model_validate({k: row[k] for k in Trace.model_fields})
                except (ValueError, KeyError, ValidationError):
                    continue
                return {
                    "call": trace.model_dump(),
                    "payload_bytes": {
                        "arguments": row.get("input_bytes")
                        if type(row.get("input_bytes")) is int
                        else None,
                        "result": row.get("output_bytes")
                        if type(row.get("output_bytes")) is int
                        else None,
                    },
                    "measurement_scope": "Tool JSON only. Excludes trace, transport envelope and model usage.",
                }
    except FileNotFoundError:
        pass
    raise ResourceNotFoundError("Completed trace not found in the local audit log.")


def database_state() -> str:
    path = config.STATE / "state.sqlite3"
    if not path.is_file():
        return "not_initialized"
    from contextlib import closing

    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as con:
        version = con.execute("PRAGMA user_version").fetchone()[0]
        if con.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok":
            return "invalid"
    if version > SCHEMA_VERSION:
        return "newer"
    return "migration_needed" if version < SCHEMA_VERSION else "ok"
