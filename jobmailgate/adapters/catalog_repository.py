"""Atomic catalog persistence and identity reconciliation."""

import uuid
from typing import Callable, cast

from jobmailgate import store
from jobmailgate.adapters import sql
from jobmailgate.domain.records import ActiveCatalogRow, CatalogRow, InactiveCatalogRow


def refresh(
    entries: list[CatalogRow], normalize: Callable[[str], str]
) -> tuple[list[ActiveCatalogRow], list[InactiveCatalogRow]]:
    with store.connection(write=True) as con:
        old = con.execute(sql.CATALOG_REFRESH_SELECT).fetchall()
        by_key = {
            (normalize(x["company"]), normalize(x["title"]), normalize(x["url"])): x for x in old
        }
        con.execute(sql.CATALOG_REFRESH_UPDATE)
        for entry in entries:
            key = (normalize(entry["company"]), normalize(entry["title"]), normalize(entry["url"]))
            match = by_key.get(key)
            entry["id"] = match["id"] if match else uuid.uuid4().hex
            con.execute(
                sql.CATALOG_REFRESH_INSERT,
                (entry["id"], entry["company"], entry["title"], entry["url"], entry["row"]),
            )
        inactive = [
            cast(InactiveCatalogRow, dict(row)) for row in con.execute(sql.CATALOG_REFRESH_SELECT_2)
        ]
        return cast(list[ActiveCatalogRow], entries), inactive


def reconcile(old_id: str, new_id: str, target: ActiveCatalogRow) -> None:
    with store.connection(write=True) as con:
        if not con.execute(sql.CATALOG_RECONCILE_SELECT, (old_id,)).fetchone():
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
