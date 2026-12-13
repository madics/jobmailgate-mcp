"""Resume review from persisted candidates without retrieving message bodies."""

import base64
import json
from datetime import datetime
from typing import Any

from jobmailgate import runs
from jobmailgate.adapters import batch_review_repository
from jobmailgate.application.discovery import require_discovery_completed
from jobmailgate.domain.windows import since_millis


def review_batch(
    run_id: str,
    cursor: str = "",
    limit: int = 50,
    *,
    candidate_scope: str = "all",
    received_after: str = "",
    view: str = "detailed",
) -> dict[str, Any]:
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100.")
    if candidate_scope not in {"all", "new", "window_unfinished"} or view not in {
        "compact",
        "detailed",
    }:
        raise ValueError("Invalid review scope or view.")
    received_ms = since_millis(received_after)
    if received_ms is not None and datetime.fromisoformat(received_after).microsecond % 1000 == 0:
        received_ms += 1
    query = [candidate_scope, received_ms, view]
    after = ("", "")
    if cursor:
        try:
            key = json.loads(base64.urlsafe_b64decode(cursor))
            bound_run, job_id, message_id = key[:3]
            if (
                bound_run != run_id
                or not isinstance(job_id, str)
                or not isinstance(message_id, str)
                or key[3:] != [query]
                and not (len(key) == 3 and query == ["all", None, "detailed"])
            ):
                raise ValueError
        except (ValueError, TypeError):
            raise ValueError("Invalid cursor for this review run.") from None
        after = (job_id, message_id)
    with runs.scope(run_id):
        require_discovery_completed(run_id)
        rows = batch_review_repository.page(
            run_id,
            after,
            limit + 1,
            candidate_scope=candidate_scope,
            received_ms=received_ms,
            compact=view == "compact",
        )
    next_cursor = None
    if len(rows) > limit:
        last = rows[limit - 1]
        key = [run_id, last["job_id"], last["message_id"], query]
        next_cursor = base64.urlsafe_b64encode(json.dumps(key).encode()).decode()
    return {"run_id": run_id, "candidates": rows[:limit], "next_cursor": next_cursor}
