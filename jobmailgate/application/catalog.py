import re
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Iterator

from jobmailgate import store
from jobmailgate.adapters import catalog_repository
from jobmailgate.domain.errors import ResourceNotFoundError
from jobmailgate.domain.records import ActiveCatalogRow, CatalogRow, HistoryRow, InactiveCatalogRow

CATALOG: ContextVar[list[ActiveCatalogRow] | None] = ContextVar("catalog_snapshot", default=None)


@contextmanager
def catalog_scope(entries: list[ActiveCatalogRow]) -> Iterator[None]:
    token = CATALOG.set(entries)
    try:
        yield
    finally:
        CATALOG.reset(token)


def fingerprint() -> str:
    from jobmailgate.adapters.backends import backend

    return backend().fingerprint()


def rows() -> list[CatalogRow]:
    from jobmailgate.adapters.backends import backend

    return backend().read_catalog()


def norm(value: str) -> str:
    return re.sub(r"\s+", " ", value.strip()).casefold()


def refresh() -> tuple[list[ActiveCatalogRow], list[InactiveCatalogRow]]:
    snapshot = CATALOG.get()
    if snapshot is not None:
        return snapshot, []
    entries = rows()
    keys = [(norm(r["company"]), norm(r["title"]), norm(r["url"])) for r in entries]
    if len(keys) != len(set(keys)):
        raise ValueError("Duplicate company/title/link rows require manual resolution.")
    return catalog_repository.refresh(entries, norm)


def job(job_id: str) -> ActiveCatalogRow:
    entries, _ = refresh()
    found = [r for r in entries if r["id"] == job_id]
    if len(found) != 1:
        raise ResourceNotFoundError(
            "Job not found in current workbook or needs identity reconciliation."
        )
    return found[0]


def reconcile(old_id: str, new_id: str) -> None:
    """Human-confirmed identity change; preserve the old id and all history."""
    entries, _ = refresh()
    target = next((r for r in entries if r["id"] == new_id), None)
    if not target or old_id == new_id:
        raise ValueError("Invalid replacement job.")
    catalog_repository.reconcile(old_id, new_id, target)
    store.audit("identity_reconciled", old_id=old_id, replaced_id=new_id, new_job=target)


def application_history(job_id: str) -> list[HistoryRow]:
    job(job_id)
    from jobmailgate.adapters.backends import backend

    return backend().read_history(job_id)
