"""Persist one preparation outcome and fact set per batch request."""

import hashlib
import json
import uuid
from dataclasses import dataclass
from typing import Any

from jobmailgate import store
from jobmailgate.adapters.database import atomic_write as atomic_write
from jobmailgate.domain.analysis_plans import AnalysisItem
from jobmailgate.domain.errors import ConflictError


@dataclass(frozen=True)
class PlanRequest:
    analysis_id: str
    run_id: str
    job_id: str
    request_id: str
    digest: str

    @classmethod
    def from_item(cls, run_id: str, item: AnalysisItem) -> "PlanRequest":
        key = json.dumps([run_id, item.request_id], separators=(",", ":"))
        return cls(
            uuid.uuid5(uuid.NAMESPACE_URL, "jobmailgate:analysis:" + key).hex,
            run_id,
            item.job_id,
            item.request_id,
            hashlib.sha256(item.fingerprint_input().encode()).hexdigest(),
        )


def previous(request: PlanRequest) -> dict[str, Any] | None:
    with store.connection() as con:
        row = con.execute(
            "SELECT * FROM analysis_plans WHERE run_id=? AND request_id=?",
            (request.run_id, request.request_id),
        ).fetchone()
    if row is None:
        return None
    if row["digest"] != request.digest:
        raise ConflictError("This request_id was already used with different analysis content.")
    return dict(row)


def save(
    request: PlanRequest,
    message_ids: list[str],
    facts: dict[str, Any],
    note: str,
    case_ids: dict[str, str],
    proposal_id: str | None,
    state: str,
) -> dict[str, Any]:
    with store.connection(write=True) as con:
        con.execute(
            "INSERT INTO analysis_plans VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                request.analysis_id,
                request.run_id,
                request.job_id,
                request.request_id,
                request.digest,
                json.dumps(message_ids, ensure_ascii=False),
                json.dumps(facts, ensure_ascii=False),
                note,
                json.dumps(case_ids, ensure_ascii=False),
                proposal_id,
                state,
                store.now(),
            ),
        )
    result = previous(request)
    assert result is not None
    return result


def linked(proposal_ids: list[str]) -> dict[str, dict[str, Any]]:
    placeholders = ",".join("?" for _ in proposal_ids)
    with store.connection() as con:
        rows = con.execute(
            "SELECT a.*,p.state AS proposal_state,("
            "SELECT b.outcome FROM write_batches b JOIN json_each(b.proposal_ids) ids "
            "WHERE ids.value=a.proposal_id ORDER BY b.created_at DESC,b.rowid DESC LIMIT 1"
            ") AS journal_outcome "
            "FROM analysis_plans a JOIN proposals p ON p.id=a.proposal_id "
            f"WHERE a.proposal_id IN ({placeholders})",
            proposal_ids,
        ).fetchall()
    return {row["proposal_id"]: dict(row) for row in rows}


def update_state(analysis_id: str, state: str) -> None:
    with store.connection(write=True) as con:
        con.execute(
            "UPDATE analysis_plans SET state=? WHERE id=? AND state<>'completed'",
            (state, analysis_id),
        )
