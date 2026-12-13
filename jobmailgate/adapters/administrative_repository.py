"""Idempotency and run ownership for administrative proposals."""

import json
from typing import Any

from jobmailgate import store


def previous(run_id: str, request_id: str) -> dict[str, Any] | None:
    with store.connection() as con:
        row = con.execute(
            "SELECT digest,proposal_id FROM administrative_proposals WHERE run_id=? AND request_id=?",
            (run_id, request_id),
        ).fetchone()
        return dict(row) if row else None


def save(run_id: str, request_id: str, job_id: str, digest: str, proposal_id: str) -> None:
    with store.connection(write=True) as con:
        con.execute(
            "INSERT INTO administrative_proposals VALUES(?,?,?,?,?)",
            (run_id, request_id, job_id, digest, proposal_id),
        )


def scopes(ids: list[str]) -> dict[str, tuple[str, str]]:
    with store.connection() as con:
        return {
            row["proposal_id"]: (row["run_id"], row["job_id"])
            for row in con.execute(
                "SELECT proposal_id,run_id,job_id FROM administrative_proposals "
                "WHERE proposal_id IN (SELECT value FROM json_each(?))",
                (json.dumps(ids),),
            )
        }
