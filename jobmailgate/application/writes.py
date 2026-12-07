"""Proposal preparation and backend-independent write orchestration."""

import uuid
from typing import Any

from jobmailgate import config, mail_cache, metrics, proposals, runs, store
from jobmailgate.adapters import status_repository
from jobmailgate.adapters.backends import backend
from jobmailgate.domain.records import ProposalInput, WriteBatchResult


def create(job_id: str, payload: ProposalInput, run_id: str = "") -> str:
    with runs.scope(run_id, job_id):
        job = proposals.validate(job_id, payload)
        baseline = backend().prepare(job, payload, run_id)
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
    with metrics.collect() as measurements:
        results = backend().apply(proposal_ids)
    confirmed = [row["proposal_id"] for row in results if row["state"] == "applied"]
    status_repository.record_confirmed(confirmed, runs.source_identity(), mail_cache.account_key())
    by_id = {result["proposal_id"]: result for result in results}
    return {"results": [by_id[pid] for pid in proposal_ids], "metrics": measurements}


def load_proposals(ids: list[str]) -> list[dict[str, Any] | None]:
    return store.SQLiteRepository(config.STATE).load_proposals(ids)
