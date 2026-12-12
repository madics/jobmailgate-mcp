"""Prepare evidence and proposals in per-item local transactions."""

import json
import logging
from typing import Any, cast

from jobmailgate import agent_flow, analysis, config, proposals, runs, store
from jobmailgate.adapters import analysis_plan_repository as plans
from jobmailgate.application import writes
from jobmailgate.application.discovery import repository as run_repository
from jobmailgate.domain.analysis_plans import (
    CASE_FIELDS,
    STAGE_FIELDS,
    AnalysisItem,
    case_identifier,
    merge_changes,
)
from jobmailgate.domain.errors import ApplicationError, ErrorCode
from jobmailgate.domain.models import Proposal
from jobmailgate.domain.records import HistoryRow, ProposalInput
from jobmailgate.runtime import SCOPED_CANDIDATES


def _response(row: dict[str, Any], *, reused: bool) -> dict[str, Any]:
    return {
        "request_id": row["request_id"],
        "job_id": row["job_id"],
        "analysis_id": row["id"],
        "proposal_id": row["proposal_id"],
        "case_ids": json.loads(row["case_ids"]),
        "state": row["state"],
        "reused": reused,
    }


def _project_history(history: list[HistoryRow], payload: dict[str, Any]) -> list[HistoryRow]:
    changed = {case["id"] for case in payload["cases"]}
    rows = [row for row in history if row["values"].get("ID prijave") not in changed]

    def record(
        sheet: str, case_id: str, item: dict[str, Any], fields: dict[str, str]
    ) -> HistoryRow:
        return {
            "sheet": sheet,
            "values": {
                "ID prijave": case_id,
                "Izvori": ", ".join(item.get("sources", [])),
                **{
                    column: proposals.safe(item.get(key))
                    if config.BACKEND == "xlsx"
                    else item.get(key)
                    for key, column in fields.items()
                },
            },
        }

    for case in payload["cases"]:
        rows.append(record("Prijave", case["id"], case, CASE_FIELDS))
        for stage in case.get("stages", []):
            rows.append(record(f"Faza {stage['number']}", case["id"], stage, STAGE_FIELDS))
    return rows


def _prepare(run_id: str, item: AnalysisItem) -> dict[str, Any]:
    request = plans.PlanRequest.from_item(run_id, item)
    with runs.scope(run_id, item.job_id), plans.atomic_write():
        existing = plans.previous(request)
        if existing is not None:
            return _response(existing, reused=True)
        selected = run_repository.candidate_ids(run_id, item.job_id)
        if not set(item.message_ids) <= selected:
            raise ValueError("Selected messages must belong to this job and review run.")
        case_ids: dict[str, str] = {}
        for assignment in item.assignments:
            new_id = (
                case_identifier(request.analysis_id, assignment.case_key)
                if assignment.case_key
                else None
            )
            case_id = assignment.case_id or ""
            for index in range(0, len(assignment.message_ids), agent_flow.MAX_READ):
                assigned = agent_flow.assign(
                    item.job_id,
                    assignment.message_ids[index : index + agent_flow.MAX_READ],
                    case_id,
                    assignment.label,
                    new_case_id=new_id,
                )
                case_id = assigned["case_id"]
            if assignment.case_key:
                case_ids[assignment.case_key] = case_id

        def replace_case_keys(data: dict[str, Any]) -> dict[str, Any]:
            return {
                **data,
                "cases": [
                    {**case, "id": case_ids.get(case["id"], case["id"])}
                    for case in data.get("cases", [])
                ],
            }

        facts = replace_case_keys(item.facts.model_dump(mode="json", exclude_unset=True))
        serialized_facts = json.dumps(facts, ensure_ascii=False)
        proposal_id = None
        state = "completed"
        if item.changes is None:
            runs.complete(
                run_id,
                item.job_id,
                item.message_ids,
                "no_change",
                item.note,
                serialized_facts,
                analysis_id=request.analysis_id,
            )
        else:
            proposal = Proposal.model_validate(
                replace_case_keys(item.changes.model_dump(mode="json", exclude_unset=True))
            )
            history = runs.history(run_id, item.job_id) if proposal.cases or facts["cases"] else []
            payload = merge_changes(proposal, history)
            analysis.validate(
                item.job_id, item.message_ids, serialized_facts, _project_history(history, payload)
            )
            proposal_id = writes.create(item.job_id, cast(ProposalInput, payload), run_id)
            state = "prepared"
        row = plans.save(request, item.message_ids, facts, item.note, case_ids, proposal_id, state)
        return _response(row, reused=False)


def prepare_batch(run_id: str, items: list[AnalysisItem]) -> dict[str, Any]:
    if not 1 <= len(items) <= 20 or len({item.job_id for item in items}) != len(items):
        raise ValueError("Provide 1–20 items with at most one item per job.")
    size = len(json.dumps({"run_id": run_id, "items": []}, ensure_ascii=False).encode())
    size += sum(len(item.fingerprint_input().encode()) for item in items) + len(items) - 1
    if size > 1024 * 1024:
        raise ValueError("The analysis batch must fit within 1 MiB.")
    with runs.scope(run_id):
        from jobmailgate.application.discovery import require_discovery_completed

        require_discovery_completed(run_id)
        results = []
        token = SCOPED_CANDIDATES.set(True)
        try:
            for item in items:
                try:
                    result = _prepare(run_id, item)
                except (ApplicationError, ValueError) as exc:
                    error = (
                        exc
                        if isinstance(exc, ApplicationError)
                        else ApplicationError(ErrorCode.INVALID_INPUT, str(exc))
                    )
                    result = {
                        "request_id": item.request_id,
                        "job_id": item.job_id,
                        "state": "error",
                        "error": error.response(),
                    }
                except Exception:
                    logging.getLogger(__name__).exception(
                        "Batch preparation failed for trace %s", store.TRACE_ID.get()
                    )
                    result = {
                        "request_id": item.request_id,
                        "job_id": item.job_id,
                        "state": "error",
                        "error": ApplicationError(
                            ErrorCode.INTERNAL, "Preparation failed. Inspect the trace log."
                        ).response(),
                    }
                results.append(result)
        finally:
            SCOPED_CANDIDATES.reset(token)
    return {"run_id": run_id, "results": results}
