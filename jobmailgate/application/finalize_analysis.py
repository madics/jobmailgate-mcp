"""Verify the facts of linked proposals after the backend confirms a write."""

import json
import logging
from typing import Any

from jobmailgate import runs, store
from jobmailgate.adapters import analysis_plan_repository as plans
from jobmailgate.domain.errors import ApplicationError, ErrorCode
from jobmailgate.domain.records import WriteOutcome


def resume_write_result(plan: dict[str, Any]) -> WriteOutcome | None:
    """Report a journaled write without asking the backend to replay it."""
    if plan["proposal_state"] != "applied":
        return None
    formatting_changed = (
        plan["journal_outcome"] == "applied_format_changed" or plan["state"] == "format_changed"
    )
    return {
        "proposal_id": plan["proposal_id"],
        "state": "applied_format_changed" if formatting_changed else "applied",
        "replayed": False,
    }


def finalize(result: WriteOutcome, plan: dict[str, Any]) -> None:
    result["analysis_id"] = plan["id"]
    result["analysis_state"] = "pending"
    if result["state"] not in {"applied", "applied_format_changed"}:
        return
    try:
        with plans.atomic_write():
            current = plans.linked([result["proposal_id"]])[result["proposal_id"]]
            durable = resume_write_result(current)
            if result["state"] == "applied_format_changed" or (
                durable is not None and durable["state"] == "applied_format_changed"
            ):
                result["state"] = "applied_format_changed"
                result["analysis_state"] = "format_changed"
                plans.update_state(plan["id"], "format_changed")
                return
            if current["state"] != "completed":
                runs.complete(
                    current["run_id"],
                    current["job_id"],
                    json.loads(current["message_ids"]),
                    "proposal_created",
                    current["note"],
                    current["facts"],
                    analysis_id=current["id"],
                )
                plans.update_state(current["id"], "completed")
        result["analysis_state"] = "completed"
    except Exception:
        logging.getLogger(__name__).exception(
            "Analysis verification failed after write; trace_id=%s", store.TRACE_ID.get()
        )
        result["analysis_state"] = "applied_unfinished"
        try:
            plans.update_state(plan["id"], "applied_unfinished")
        except Exception:
            logging.getLogger(__name__).exception(
                "Could not record unfinished analysis; trace_id=%s", store.TRACE_ID.get()
            )
        result["analysis_error"] = ApplicationError(
            ErrorCode.CONFLICT,
            "Write confirmed. Saved facts still need verification. Retry this proposal ID.",
            retryable=True,
        ).response()
