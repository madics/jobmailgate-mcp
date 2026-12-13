"""Proposal preparation and backend-independent write orchestration."""

import uuid
from typing import Any

from jobmailgate import config, mail_cache, metrics, proposals, runs, store
from jobmailgate.adapters import (
    administrative_repository,
    analysis_plan_repository,
    status_repository,
)
from jobmailgate.adapters.backends import backend
from jobmailgate.application import finalize_analysis
from jobmailgate.domain.errors import ErrorCode
from jobmailgate.domain.ports import Baseline
from jobmailgate.domain.records import ProposalInput, WriteBatchResult, WriteOutcome


def create(job_id: str, payload: ProposalInput, run_id: str = "") -> str:
    with runs.scope(run_id, job_id):
        job = proposals.validate(job_id, payload)
        baseline = backend().prepare(job, payload, run_id)
        return persist_proposal(job_id, payload, run_id, baseline)


def persist_proposal(job_id: str, payload: ProposalInput, run_id: str, baseline: Baseline) -> str:
    pid = uuid.uuid4().hex
    store.SQLiteRepository(config.STATE).save_proposal(
        pid, job_id, payload, run_id, baseline, mail_cache.account_key()
    )
    store.audit(
        "proposal_created",
        job_id=job_id,
        proposal_id=pid,
        run_id=run_id,
        proposal=payload,
        version=2,
    )
    return pid


def apply_changes(proposal_ids: list[str]) -> WriteBatchResult:
    runs.identifiers(proposal_ids, "proposal_ids")
    linked = analysis_plan_repository.linked(proposal_ids)
    administrative = administrative_repository.scopes(proposal_ids)
    outcome: dict[str, WriteOutcome] = {}
    allowed: dict[str, dict[str, Any]] = {}
    pending = []
    for pid in proposal_ids:
        if pid in administrative:
            try:
                with runs.scope(*administrative[pid]):
                    pass
            except ValueError:
                outcome[pid] = {
                    "proposal_id": pid,
                    "state": "error",
                    "error_code": ErrorCode.AUTHORIZATION.value,
                    "error": "Proposal is outside the current source or Gmail authorization.",
                }
                continue
        if pid in linked:
            plan = linked[pid]
            try:
                with runs.scope(plan["run_id"], plan["job_id"]):
                    pass
            except ValueError:
                outcome[pid] = {
                    "proposal_id": pid,
                    "state": "error",
                    "error_code": ErrorCode.AUTHORIZATION.value,
                    "error": "Proposal is outside the current source or Gmail authorization.",
                }
                continue
            allowed[pid] = plan
            recorded = finalize_analysis.resume_write_result(plan)
            if recorded is not None:
                outcome[pid] = recorded
                continue
        pending.append(pid)
    with metrics.collect() as measurements:
        if pending:
            outcome.update({row["proposal_id"]: row for row in backend().apply(pending)})
        for pid, plan in allowed.items():
            finalize_analysis.finalize(outcome[pid], plan)
    confirmed = [
        row["proposal_id"]
        for row in outcome.values()
        if row["state"] == "applied" and "replayed" not in row
    ]
    status_repository.record_confirmed(confirmed, runs.source_identity(), mail_cache.account_key())
    return {"results": [outcome[pid] for pid in proposal_ids], "metrics": measurements}


def load_proposals(ids: list[str]) -> list[dict[str, Any] | None]:
    return store.SQLiteRepository(config.STATE).load_proposals(ids)
