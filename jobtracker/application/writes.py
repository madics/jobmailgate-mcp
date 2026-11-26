"""Proposal preparation and backend-independent write orchestration."""

import json
import uuid
from typing import Any

from jobtracker import mail_cache, metrics, proposals, runs, store
from jobtracker.adapters import sql
from jobtracker.adapters.backends import backend


def create(job_id: str, payload: Any, run_id: str = "") -> str:
    with runs.scope(run_id, job_id):
        job = proposals.validate(job_id, payload)
        baseline = backend().prepare(job, payload, run_id)
        pid = uuid.uuid4().hex
        with store.connection(write=True) as con:
            con.execute(
                sql.WRITES_CREATE_INSERT,
                (pid, job_id, json.dumps(payload, ensure_ascii=False), "", "pending", store.now()),
            )
            con.execute(
                sql.WRITES_CREATE_INSERT_2,
                (pid, run_id or None, 2, json.dumps(baseline, ensure_ascii=False)),
            )
            for case in payload["cases"]:
                sources = set(case.get("sources", []))
                for stage in case.get("stages", []):
                    sources.update(stage.get("sources", []))
                con.executemany(
                    sql.WRITES_CREATE_DELETE,
                    [(job_id, mid, mail_cache.account_key()) for mid in sources],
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


def apply_changes(proposal_ids: list[str]) -> dict[str, Any]:
    runs.identifiers(proposal_ids, "proposal_ids")
    with metrics.collect() as measurements:
        results = backend().apply(proposal_ids)
    by_id = {result["proposal_id"]: result for result in results}
    return {"results": [by_id[pid] for pid in proposal_ids], "metrics": measurements}


def load_proposals(ids: Any) -> Any:
    with store.connection() as con:
        return [
            dict(r) if r else None
            for pid in ids
            for r in [con.execute(sql.WRITES_LOAD_PROPOSALS_SELECT, (pid,)).fetchone()]
        ]
