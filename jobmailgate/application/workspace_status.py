"""Local-only status across discovery, analysis and confirmed writes."""

from typing import Any

from jobmailgate import config, mail_cache
from jobmailgate.adapters import status_repository
from jobmailgate.application.discovery import source_identity
from jobmailgate.application.search_worker import active_runs, latest_run


def status(
    *, view: str = "summary", unfinished_offset: int = 0, gap_offset: int = 0, limit: int = 50
) -> dict[str, Any]:
    if (
        view not in {"summary", "details"}
        or not 1 <= limit <= 100
        or min(unfinished_offset, gap_offset) < 0
    ):
        raise ValueError("Invalid workspace status view or pagination.")
    source = source_identity()
    account = mail_cache.account_key()
    return {
        "source": {
            "backend": config.BACKEND,
            "document": config.SPREADSHEET_ID
            if config.BACKEND == "sheets"
            else config.WORKBOOK.name,
            "source_id": source,
            "account_scope": account,
        },
        **status_repository.read(
            source,
            account,
            details=view == "details",
            unfinished_offset=unfinished_offset,
            gap_offset=gap_offset,
            limit=limit,
        ),
        "active_search_runs": active_runs(source, account),
        "latest_search_run": latest_run(source, account),
    }
