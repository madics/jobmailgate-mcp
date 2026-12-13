"""Bounded read of candidates and known case context for one run."""

import json
from typing import Any

from jobmailgate import analysis, store


def page(
    run_id: str,
    after: tuple[str, str],
    limit: int,
    *,
    candidate_scope: str = "all",
    received_ms: int | None = None,
    compact: bool = False,
) -> list[dict[str, Any]]:
    with store.connection() as con:
        rows = con.execute(
            """
            SELECT j.job_id,p.message_id,p.header,p.read_at,p.assigned_case_id,c.label,
                j.new_message_ids,
                EXISTS (SELECT 1 FROM json_each(j.new_message_ids)
                    WHERE value=p.message_id) AS is_new,
                CAST(json_extract(p.header,'$.metadata.internal_date') AS INTEGER) AS received
            FROM run_jobs j JOIN operation_runs o ON o.id=j.run_id
            JOIN json_each(j.candidate_ids) ids
            JOIN candidate_provenance p ON p.job_id=j.job_id AND p.message_id=ids.value
                AND p.account=o.account AND p.source_id=o.source_id
            LEFT JOIN cases c ON c.id=p.assigned_case_id AND c.job_id=p.job_id
            WHERE j.run_id=:run_id AND p.header IS NOT NULL AND (j.job_id,p.message_id) > (:job,:message)
                AND NOT EXISTS (
                    SELECT 1 FROM messages m WHERE m.job_id=p.job_id
                    AND m.message_id=p.message_id AND m.state='rejected'
                )
            AND (:received_ms IS NULL OR received >= :received_ms)
                AND (:scope <> 'new' OR is_new)
                AND (:scope <> 'window_unfinished' OR (
                    (j.review_window IS NOT NULL OR :received_ms IS NOT NULL)
                    AND (json_extract(j.review_window,'$.since_ms') IS NULL
                         OR received >= json_extract(j.review_window,'$.since_ms'))
                    AND (json_extract(j.review_window,'$.before_ms') IS NULL
                         OR received < json_extract(j.review_window,'$.before_ms'))
                    AND NOT EXISTS (
                        SELECT 1 FROM analysis_receipts v
                        JOIN analysis_results a USING(job_id,message_id,account)
                        JOIN operation_runs prior ON prior.id=a.run_id
                        WHERE v.job_id=p.job_id AND v.message_id=p.message_id
                        AND v.account=p.account AND v.version=:version
                        AND prior.source_id=p.source_id
                        AND a.outcome IN ('no_change','proposal_created')
                    )
                ))
            ORDER BY j.job_id,p.message_id LIMIT :limit
            """,
            {
                "run_id": run_id,
                "job": after[0],
                "message": after[1],
                "limit": limit,
                "scope": candidate_scope,
                "received_ms": received_ms,
                "version": analysis.VERSION,
            },
        ).fetchall()
        catalog = (
            {}
            if compact
            else {
                job["id"]: job
                for job in json.loads(
                    con.execute(
                        "SELECT catalog FROM operation_runs WHERE id=?", (run_id,)
                    ).fetchone()[0]
                )
            }
        )
    result = []
    for row in rows:
        candidate = json.loads(row["header"])
        metadata = candidate["metadata"]
        if compact:
            headers = {item["name"].casefold(): item["value"] for item in metadata["headers"]}
            result.append(
                {
                    "job_id": row["job_id"],
                    "message_id": row["message_id"],
                    "internal_date": metadata["internal_date"],
                    "sender": headers.get("from", ""),
                    "subject": headers.get("subject", ""),
                    "inclusion_reason": (
                        "new_in_run"
                        if row["is_new"]
                        else "previously_discovered"
                        if row["new_message_ids"] is not None
                        else "saved_candidate"
                    ),
                }
            )
            continue
        job = catalog[row["job_id"]]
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
