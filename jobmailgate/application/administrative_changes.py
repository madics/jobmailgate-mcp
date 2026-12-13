"""Prepare reviewed status-only decisions against a shared document baseline."""

import hashlib
import logging
from typing import Any

from jobmailgate import proposals, runs, store
from jobmailgate.adapters import administrative_repository as repository
from jobmailgate.adapters.backends import SheetsBackend, backend
from jobmailgate.adapters.database import atomic_write
from jobmailgate.application.discovery import require_discovery_completed
from jobmailgate.application.writes import persist_proposal
from jobmailgate.domain.errors import ApplicationError, ConflictError, ErrorCode
from jobmailgate.domain.models import AdministrativeChange
from jobmailgate.domain.records import ProposalInput


def prepare_batch(run_id: str, items: list[AdministrativeChange]) -> dict[str, Any]:
    if not 1 <= len(items) <= 20 or len({item.job_id for item in items}) != len(items):
        raise ValueError("Provide 1–20 administrative decisions with one item per job.")
    if len({item.request_id for item in items}) != len(items):
        raise ValueError("Administrative request IDs must be unique within a batch.")
    table = backend()
    snapshot = None
    snapshot_error: Exception | None = None
    results = []
    with runs.scope(run_id):
        require_discovery_completed(run_id)
        for item in items:
            result = {"job_id": item.job_id, "request_id": item.request_id}
            digest = hashlib.sha256(item.model_dump_json().encode()).hexdigest()
            try:
                with runs.scope(run_id, item.job_id):
                    saved = repository.previous(run_id, item.request_id)
                    if saved is None:
                        payload: ProposalInput = {
                            "job_status": item.target_status,
                            "cases": [],
                            "decision": {"note": item.note},
                        }
                        job = proposals.validate(item.job_id, payload)
                        if isinstance(table, SheetsBackend):
                            if snapshot_error is not None:
                                raise snapshot_error
                            if snapshot is None:
                                try:
                                    snapshot = runs.document(run_id)
                                except Exception as exc:
                                    snapshot_error = exc
                                    raise
                            current, baseline = table.prepare_status(snapshot, job, payload)
                        else:
                            baseline = table.prepare(job, payload, run_id)
                            current = str(baseline.get("status") or "")
                        if current != item.expected_status:
                            raise ConflictError("Current status differs from the expected status.")
                        with atomic_write():
                            saved = repository.previous(run_id, item.request_id)
                            if saved is None:
                                pid = persist_proposal(item.job_id, payload, run_id, baseline)
                                repository.save(run_id, item.request_id, item.job_id, digest, pid)
                                results.append(
                                    {
                                        **result,
                                        "state": "prepared",
                                        "proposal_id": pid,
                                        "reused": False,
                                    }
                                )
                                continue
                    if saved["digest"] != digest:
                        raise ConflictError(
                            "This request ID already represents a different decision."
                        )
                    results.append(
                        {
                            **result,
                            "state": "prepared",
                            "proposal_id": saved["proposal_id"],
                            "reused": True,
                        }
                    )
            except Exception as exc:
                if isinstance(exc, ApplicationError):
                    error = exc
                elif isinstance(exc, ValueError):
                    error = ApplicationError(ErrorCode.INVALID_INPUT, str(exc))
                else:
                    logging.getLogger(__name__).exception(
                        "Administrative proposal failed; trace_id=%s", store.TRACE_ID.get()
                    )
                    error = ApplicationError(
                        ErrorCode.INTERNAL, "Administrative preparation failed."
                    )
                results.append({**result, "state": "error", "error": error.response()})
    return {"run_id": run_id, "results": results}
