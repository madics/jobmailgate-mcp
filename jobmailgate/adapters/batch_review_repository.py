"""Bounded read of candidates and known case context for one run."""

import json
from typing import Any

from jobmailgate import store


def page(run_id: str, after: tuple[str, str], limit: int) -> list[dict[str, Any]]:
    with store.connection() as con:
        rows = con.execute(
            """
            SELECT j.job_id,p.message_id,p.header,p.read_at,p.assigned_case_id,c.label
            FROM run_jobs j JOIN operation_runs o ON o.id=j.run_id
            JOIN json_each(j.candidate_ids) ids
            JOIN candidate_provenance p ON p.job_id=j.job_id AND p.message_id=ids.value
                AND p.account=o.account AND p.source_id=o.source_id
            LEFT JOIN cases c ON c.id=p.assigned_case_id AND c.job_id=p.job_id
            WHERE j.run_id=? AND p.header IS NOT NULL AND (j.job_id,p.message_id) > (?,?)
                AND NOT EXISTS (
                    SELECT 1 FROM messages m WHERE m.job_id=p.job_id
                    AND m.message_id=p.message_id AND m.state='rejected'
                )
            ORDER BY j.job_id,p.message_id LIMIT ?
            """,
            (run_id, *after, limit),
        ).fetchall()
        catalog = {
            job["id"]: job
            for job in json.loads(
                con.execute("SELECT catalog FROM operation_runs WHERE id=?", (run_id,)).fetchone()[
                    0
                ]
            )
        }
    result = []
    for row in rows:
        candidate = json.loads(row["header"])
        job = catalog[row["job_id"]]
        metadata = candidate["metadata"]
        result.append(
            {
                "job_id": row["job_id"],
                "company": job["company"],
                "title": job["title"],
                "status": job["status"],
                "message_id": row["message_id"],
                "thread_id": metadata["thread_id"],
                "internal_date": metadata["internal_date"],
                "headers": metadata["headers"],
                "classification": candidate["classification"],
                "read_at": row["read_at"],
                "case_id": row["assigned_case_id"],
                "case_label": row["label"],
            }
        )
    return result
