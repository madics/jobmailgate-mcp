"""Atomic catalog persistence and identity reconciliation."""

import uuid
from typing import Any, Callable

from jobtracker import store
from jobtracker.adapters import sql


def refresh(entries: list[dict[str, Any]], normalize: Callable[[str], str]) -> list[dict[str, Any]]:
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
        return [dict(row) for row in con.execute(sql.CATALOG_REFRESH_SELECT_2)]


def reconcile(old_id: str, new_id: str, target: dict[str, Any]) -> None:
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
