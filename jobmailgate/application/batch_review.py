"""Resume review from persisted candidates without retrieving message bodies."""

import base64
import json
from typing import Any

from jobmailgate import runs
from jobmailgate.adapters import batch_review_repository
from jobmailgate.application.discovery import require_discovery_completed


def review_batch(run_id: str, cursor: str = "", limit: int = 50) -> dict[str, Any]:
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100.")
    after = ("", "")
    if cursor:
        try:
            bound_run, job_id, message_id = json.loads(base64.urlsafe_b64decode(cursor))
            if (
                bound_run != run_id
                or not isinstance(job_id, str)
                or not isinstance(message_id, str)
            ):
                raise ValueError
        except (ValueError, TypeError):
            raise ValueError("Invalid cursor for this review run.") from None
        after = (job_id, message_id)
    with runs.scope(run_id):
        require_discovery_completed(run_id)
        rows = batch_review_repository.page(run_id, after, limit + 1)
    next_cursor = None
    if len(rows) > limit:
        last = rows[limit - 1]
        key = [run_id, last["job_id"], last["message_id"]]
        next_cursor = base64.urlsafe_b64encode(json.dumps(key).encode()).decode()
    return {"run_id": run_id, "candidates": rows[:limit], "next_cursor": next_cursor}
