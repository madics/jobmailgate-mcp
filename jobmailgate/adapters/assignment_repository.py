"""Persistence operations for header discovery and agent assignments."""

import json
import sqlite3
from contextlib import contextmanager
from typing import Any, Iterator

from jobmailgate import store
from jobmailgate.adapters import sql
from jobmailgate.adapters.scan_repository import ScanKey


def headers(
    job_id: str, offset: int, limit: int, only_unread: bool
) -> tuple[int, list[dict[str, Any]]]:
    base = sql.ASSIGNMENTS_LIST_HEADERS_FROM
    if only_unread:
        base += " AND r.message_id IS NULL"
    with store.connection() as con:
        total = con.execute(sql.ASSIGNMENTS_LIST_HEADERS_SELECT + base, (job_id,)).fetchone()["n"]
        rows = con.execute(
            sql.ASSIGNMENTS_LIST_HEADERS_SELECT_2
            + base
            + " ORDER BY json_extract(h.metadata,'$.internal_date'),h.message_id LIMIT ? OFFSET ?",
            (job_id, limit, offset),
        ).fetchall()
        return int(total), [
            {
                "metadata": json.loads(row["metadata"]),
                "classification": row["classification"],
                "signals": json.loads(row["signals"]),
                "read_at": row["read_at"],
                "assigned_case_id": row["assigned_case_id"],
            }
            for row in rows
        ]


def discovery_context(
    job_id: str, scope: ScanKey | None = None
) -> tuple[set[str], set[str], list[str]]:
    with store.connection() as con:
        old = {
            r["message_id"]
            for r in con.execute(sql.ASSIGNMENTS__SEARCH_IN_CATALOG_SELECT, (job_id,))
        }
        rejected = {
            r["message_id"]
            for r in con.execute(sql.ASSIGNMENTS__SEARCH_IN_CATALOG_SELECT_2, (job_id,))
        }
        threads = [
            r["thread_id"]
            for r in con.execute(sql.ASSIGNMENTS__SEARCH_IN_CATALOG_SELECT_3, (job_id, job_id))
        ]
        if scope is not None:
            threads = [
                row[0]
                for row in con.execute(
                    "SELECT DISTINCT json_extract(p.header,'$.metadata.thread_id') AS thread "
                    "FROM candidate_provenance p WHERE source_id=? AND account=? AND job_id=? "
                    "AND thread<>'' AND (assigned_case_id IS NOT NULL OR EXISTS "
                    "(SELECT 1 FROM messages m WHERE m.job_id=p.job_id AND m.message_id=p.message_id "
                    "AND m.state='approved'))",
                    (scope.source_id, scope.account, job_id),
                )
            ]
        return old, rejected, threads


def save_discovery(
    job_id: str,
    candidates: list[dict[str, Any]],
    start_date: str,
    started: str,
    partial: bool = False,
    scope: ScanKey | None = None,
) -> None:
    with store.connection(write=True) as con:
        if not partial:
            con.execute(sql.ASSIGNMENTS__SEARCH_IN_CATALOG_UPDATE, (job_id,))
        for item in candidates:
            meta = item["metadata"]
            if scope is not None:
                con.execute(
                    "INSERT INTO candidate_provenance(source_id,account,job_id,message_id,discovered_at,header) "
                    "VALUES(?,?,?,?,?,?) ON CONFLICT(source_id,account,job_id,message_id) "
                    "DO UPDATE SET discovered_at=excluded.discovered_at,header=excluded.header",
                    (
                        scope.source_id,
                        scope.account,
                        job_id,
                        meta["id"],
                        started,
                        json.dumps(item, ensure_ascii=False),
                    ),
                )
            con.execute(
                sql.ASSIGNMENTS__SEARCH_IN_CATALOG_INSERT,
                (
                    job_id,
                    meta["id"],
                    meta["thread_id"],
                    json.dumps(meta, ensure_ascii=False),
                    item["classification"],
                    json.dumps(item["signals"], ensure_ascii=False),
                    started,
                ),
            )
        con.execute(sql.ASSIGNMENTS__SEARCH_IN_CATALOG_INSERT_2, (job_id, start_date, started))


def readable_candidates(job_id: str) -> tuple[set[str], set[str]]:
    with store.connection() as con:
        allowed = {
            r["message_id"] for r in con.execute(sql.ASSIGNMENTS_READ_CANDIDATES_SELECT, (job_id,))
        }
        rejected = {
            r["message_id"]
            for r in con.execute(sql.ASSIGNMENTS_READ_CANDIDATES_SELECT_2, (job_id,))
        }
        return allowed, rejected


def record_reads(job_id: str, message_ids: list[str]) -> None:
    with store.connection(write=True) as con:
        con.executemany(
            sql.ASSIGNMENTS_READ_CANDIDATES_INSERT,
            [(job_id, mid, store.now()) for mid in message_ids],
        )


class AssignmentTransaction:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def scoped_read(self, scope: ScanKey, mid: str) -> bool:
        return bool(
            self.connection.execute(
                "SELECT 1 FROM candidate_provenance WHERE source_id=? AND account=? AND job_id=? "
                "AND message_id=? AND header IS NOT NULL AND read_at IS NOT NULL",
                (scope.source_id, scope.account, scope.job_id, mid),
            ).fetchone()
        )

    def save_scoped_assignment(self, scope: ScanKey, job_id: str, mid: str, case_id: str) -> None:
        self.connection.execute(
            "INSERT INTO candidate_provenance(source_id,account,job_id,message_id,discovered_at,header,read_at,assigned_case_id) "
            "SELECT source_id,account,?,message_id,discovered_at,header,read_at,? FROM candidate_provenance "
            "WHERE source_id=? AND account=? AND job_id=? AND message_id=? "
            "ON CONFLICT(source_id,account,job_id,message_id) DO UPDATE SET assigned_case_id=excluded.assigned_case_id",
            (job_id, case_id, scope.source_id, scope.account, scope.job_id, mid),
        )

    def case_exists(self, job_id: str, case_id: str) -> bool:
        return bool(
            self.connection.execute(sql.ASSIGNMENTS_ASSIGN_SELECT, (case_id, job_id)).fetchone()
        )

    def source_facts(self, job_id: str, mid: str) -> tuple[bool, bool, bool]:
        con = self.connection
        return (
            bool(con.execute(sql.ASSIGNMENTS_ASSIGN_SELECT_2, (job_id, mid)).fetchone()),
            bool(con.execute(sql.ASSIGNMENTS_ASSIGN_SELECT_3, (job_id, mid)).fetchone()),
            bool(con.execute(sql.ASSIGNMENTS_ASSIGN_SELECT_4, (job_id, mid)).fetchone()),
        )

    def decisions(self, job_id: str, mid: str) -> tuple[dict[str, Any] | None, str | None]:
        con = self.connection
        manual = con.execute(sql.ASSIGNMENTS_ASSIGN_SELECT_5, (job_id, mid)).fetchone()
        prior = con.execute(sql.ASSIGNMENTS_ASSIGN_SELECT_6, (job_id, mid)).fetchone()
        return (dict(manual) if manual else None, prior["case_id"] if prior else None)

    def create_case(self, job_id: str, case_id: str, label: str) -> None:
        self.connection.execute(
            sql.ASSIGNMENTS_ASSIGN_INSERT, (case_id, job_id, label, store.now())
        )

    def save_assignment(self, job_id: str, source_job_id: str, mid: str, case_id: str) -> None:
        con = self.connection
        source = con.execute(sql.ASSIGNMENTS_ASSIGN_SELECT_7, (source_job_id, mid)).fetchone()
        if source_job_id != job_id:
            con.execute(
                sql.ASSIGNMENTS_ASSIGN_INSERT_2,
                (
                    job_id,
                    mid,
                    source["thread_id"],
                    source["metadata"],
                    "ambiguous",
                    json.dumps({"agent_assignment": True}),
                    store.now(),
                ),
            )
            con.execute(sql.ASSIGNMENTS_ASSIGN_INSERT_3, (job_id, mid, store.now()))
        con.execute(
            sql.ASSIGNMENTS_ASSIGN_INSERT_4, (job_id, mid, case_id, source_job_id, store.now())
        )
        con.execute(sql.ASSIGNMENTS_ASSIGN_DELETE, (job_id, mid))
        con.execute(sql.ASSIGNMENTS_ASSIGN_DELETE_2, (job_id, mid))
        con.execute(sql.ASSIGNMENTS_ASSIGN_INSERT_5, (job_id, mid, case_id, store.now()))


@contextmanager
def assignment_transaction() -> Iterator[AssignmentTransaction]:
    with store.connection(write=True) as con:
        yield AssignmentTransaction(con)
