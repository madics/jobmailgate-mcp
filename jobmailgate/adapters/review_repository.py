"""SQLite reads and atomic manual-review updates."""

import sqlite3
from contextlib import contextmanager
from typing import Any, Iterator

from jobmailgate import store
from jobmailgate.adapters import sql


def status(job_id: str, version: int) -> dict[str, Any]:
    with store.connection() as con:
        counts = {r["state"]: r["n"] for r in con.execute(sql.REVIEW_STATUS_SELECT, (job_id,))}
        assessment_counts = {
            r["classification"]: r["n"]
            for r in con.execute(sql.REVIEW_STATUS_SELECT_2, (job_id, version))
        }
        cases = [dict(r) for r in con.execute(sql.REVIEW_STATUS_SELECT_3, (job_id,))]
        last = con.execute(sql.REVIEW_STATUS_SELECT_4, (job_id,)).fetchone()
        read = con.execute(sql.REVIEW_STATUS_SELECT_5, (job_id,)).fetchone()
        header_count = con.execute(sql.REVIEW_STATUS_SELECT_6, (job_id,)).fetchone()["n"]
        assignments = con.execute(sql.REVIEW_STATUS_SELECT_7, (job_id,)).fetchone()["n"]
        recent_runs = [dict(r) for r in con.execute(sql.REVIEW_STATUS_SELECT_8, (job_id,))]
        pending_proposals = [r["id"] for r in con.execute(sql.REVIEW_STATUS_SELECT_9, (job_id,))]
    return {
        "counts": counts,
        "pending_assessments": assessment_counts,
        "pending_not_reassessed": counts.get("pending", 0) - sum(assessment_counts.values()),
        "cases": cases,
        "header_candidates": header_count,
        "agent_assignments": assignments,
        "last_successful_scan": last["completed_at"] if last else None,
        "last_read": read["last_read"],
        "recent_runs": recent_runs,
        "pending_proposal_ids": pending_proposals,
    }


class ReviewSnapshot:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def visible_job_ids(self) -> set[str]:
        return {row["job_id"] for row in self.connection.execute(sql.REVIEW_CONTEXT_SELECT)}

    def context_details(self, job_id: str) -> dict[str, Any]:
        con = self.connection
        return {
            "scanned": bool(con.execute(sql.REVIEW_CONTEXT_SELECT_2, (job_id,)).fetchone()),
            "header_count": con.execute(sql.REVIEW_CONTEXT_SELECT_3, (job_id,)).fetchone()["n"],
            "agent_count": con.execute(sql.REVIEW_CONTEXT_SELECT_4, (job_id,)).fetchone()["n"],
            "cases": [dict(r) for r in con.execute(sql.REVIEW_CONTEXT_SELECT_5, (job_id,))],
            "proposals": [dict(r) for r in con.execute(sql.REVIEW_CONTEXT_SELECT_6, (job_id,))],
            "runs": [dict(r) for r in con.execute(sql.REVIEW_CONTEXT_SELECT_7, (job_id,))],
            "proposal_history": [
                dict(r) for r in con.execute(sql.REVIEW_CONTEXT_SELECT_8, (job_id,))
            ],
            "write_history": [dict(r) for r in con.execute(sql.REVIEW_CONTEXT_SELECT_9, (job_id,))],
            "message_rows": [dict(r) for r in con.execute(sql.REVIEW_CONTEXT_SELECT_10, (job_id,))],
        }


@contextmanager
def review_snapshot() -> Iterator[ReviewSnapshot]:
    with store.connection() as con:
        yield ReviewSnapshot(con)


class ReviewTransaction:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self.connection = connection

    def messages_and_cases(self, job_id: str) -> tuple[list[str], set[str]]:
        rows = self.connection.execute(sql.REVIEW_CORRECT_SELECT, (job_id,)).fetchall()
        cases = self.connection.execute(sql.REVIEW_CORRECT_SELECT_2, (job_id,)).fetchall()
        return [r["message_id"] for r in rows], {r["id"] for r in cases}

    def create_case(self, job_id: str, case_id: str, label: str) -> None:
        self.connection.execute(sql.REVIEW_CORRECT_INSERT, (case_id, job_id, label, store.now()))

    def save_decision(self, job_id: str, message_id: str, action: str, case_id: str | None) -> None:
        self.connection.execute(
            sql.REVIEW_CORRECT_UPDATE,
            ("approved" if action == "approve" else "rejected", case_id, job_id, message_id),
        )
        self.connection.execute(sql.REVIEW_CORRECT_DELETE, (job_id, message_id))
        self.connection.execute(sql.REVIEW_CORRECT_DELETE_2, (job_id, message_id))


@contextmanager
def review_transaction() -> Iterator[ReviewTransaction]:
    with store.connection(write=True) as con:
        yield ReviewTransaction(con)
