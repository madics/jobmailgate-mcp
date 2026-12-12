"""Local-only status across discovery, analysis and confirmed writes."""

from typing import Any

from jobmailgate import config, mail_cache
from jobmailgate.adapters import status_repository
from jobmailgate.application.discovery import source_identity
from jobmailgate.application.search_worker import active_runs, latest_run


def status() -> dict[str, Any]:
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
        **status_repository.read(source, account),
        "active_search_runs": active_runs(source, account),
        "latest_search_run": latest_run(source, account),
    }
