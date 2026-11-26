import re
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Iterator

from jobtracker import store
from jobtracker.adapters import sql
from jobtracker.domain.errors import ResourceNotFoundError

CATALOG: ContextVar[list[dict[str, Any]] | None] = ContextVar("catalog_snapshot", default=None)


@contextmanager
def catalog_scope(entries: Any) -> Iterator[Any]:
    token = CATALOG.set(entries)
    try:
        yield
    finally:
        CATALOG.reset(token)


def fingerprint() -> str:
    from jobtracker.adapters.backends import backend

    return backend().fingerprint()


def rows() -> Any:
    from jobtracker.adapters.backends import backend

    return backend().read_catalog()


def norm(value: Any) -> str:
    return re.sub(r"\s+", " ", value.strip()).casefold()


def refresh() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    snapshot = CATALOG.get()
    if snapshot is not None:
        return snapshot, []
    entries = rows()
    keys = [(norm(r["company"]), norm(r["title"]), norm(r["url"])) for r in entries]
    if len(keys) != len(set(keys)):
        raise ValueError("Duplicate company/title/link rows require manual resolution.")
    with store.connection(write=True) as con:
        old = con.execute(sql.CATALOG_REFRESH_SELECT).fetchall()
        by_key = {(norm(x["company"]), norm(x["title"]), norm(x["url"])): x for x in old}
        con.execute(sql.CATALOG_REFRESH_UPDATE)
        for entry, key in zip(entries, keys):
            match = by_key.get(key)
            entry["id"] = match["id"] if match else uuid.uuid4().hex
            con.execute(
                sql.CATALOG_REFRESH_INSERT,
                (entry["id"], entry["company"], entry["title"], entry["url"], entry["row"]),
            )
        inactive = [dict(row) for row in con.execute(sql.CATALOG_REFRESH_SELECT_2)]
    return entries, inactive


def job(job_id: str) -> dict[str, Any]:
    entries, _ = refresh()
    found = [r for r in entries if r["id"] == job_id]
    if len(found) != 1:
        raise ResourceNotFoundError(
            "Job not found in current workbook or needs identity reconciliation."
        )
    return found[0]


def reconcile(old_id: Any, new_id: Any) -> Any:
    """Human-confirmed identity change; preserve the old id and all history."""
    entries, _ = refresh()
    target = next((r for r in entries if r["id"] == new_id), None)
    if not target or old_id == new_id:
        raise ValueError("Invalid replacement job.")
    with store.connection(write=True) as con:
        old = con.execute(sql.CATALOG_RECONCILE_SELECT, (old_id,)).fetchone()
        if not old:
            raise ValueError("The previous job must be inactive.")
        for table in (
            "messages",
            "cases",
            "scans",
            "proposals",
            "header_candidates",
            "candidate_reads",
            "agent_assignments",
        ):
            if con.execute(sql.CATALOG_RECONCILE_DYNAMIC(table), (new_id,)).fetchone():
                raise ValueError("The replacement already has data; automatic merge is unsafe.")
        con.execute(sql.CATALOG_RECONCILE_DELETE, (new_id,))
        con.execute(
            sql.CATALOG_RECONCILE_UPDATE,
            (target["company"], target["title"], target["url"], target["row"], old_id),
        )
    store.audit("identity_reconciled", old_id=old_id, replaced_id=new_id, new_job=target)


def application_history(job_id: str) -> Any:
    job(job_id)
    from jobtracker.adapters.backends import backend

    return backend().read_history(job_id)
