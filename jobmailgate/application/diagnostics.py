"""Report setup and access without document writes or interactive OAuth."""

import re
from collections.abc import Callable
from typing import Any

from jobmailgate import config, gmail, sheets
from jobmailgate.adapters.diagnostic_store import database_state


def doctor(online: bool) -> dict[str, Any]:
    def check(operation: Callable[[], Any]) -> str:
        try:
            operation()
        except Exception:
            # Provider and filesystem exceptions may contain account data or paths.
            return "failed"
        return "ok"

    try:
        database = database_state()
    except Exception:
        database = "failed"
    is_sheets = config.BACKEND == "sheets"
    checks = {
        "database": database,
        "document": "ok"
        if (
            bool(re.fullmatch(r"[A-Za-z0-9_-]+", config.SPREADSHEET_ID))
            if is_sheets
            else config.WORKBOOK.is_file()
        )
        else "missing_or_invalid",
        "gmail_token": "present"
        if ((config.AUTH / "token.json").is_file() or (config.STATE / "token.json").is_file())
        else "missing",
    }
    if is_sheets:
        checks["sheets_token"] = (
            "present" if (config.AUTH / "sheets-token.json").is_file() else "missing"
        )
    if online:
        checks["gmail_access"] = check(
            lambda: (
                gmail.service(persist_credentials=False)
                .users()
                .getProfile(userId="me", fields="historyId")
                .execute()
            )
        )
        if is_sheets:
            checks["sheets_access"] = (
                check(
                    lambda: sheets.execute(
                        sheets.service(persist_credentials=False)
                        .spreadsheets()
                        .get(spreadsheetId=config.SPREADSHEET_ID, fields="spreadsheetId")
                    )
                )
                if checks["document"] == "ok"
                else "skipped"
            )
    return {
        "backend": config.BACKEND,
        "online": online,
        "checks": checks,
        "ok": all(value in {"ok", "present"} for value in checks.values()),
    }
