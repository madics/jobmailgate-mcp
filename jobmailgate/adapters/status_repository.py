"""Local SQLite queries for workspace status and write confirmation."""

import json
from typing import Any

from jobmailgate import store


def record_confirmed(proposal_ids: list[str], source: str, account: str) -> None:
    if not proposal_ids:
        return
    with store.connection(write=True) as con:
        con.executemany(
            "INSERT OR IGNORE INTO confirmed_writes VALUES(?,?,?,?)",
            [(pid, source, account, store.now()) for pid in proposal_ids],
        )


def read(source: str, account: str) -> dict[str, Any]:
    with store.connection() as con:
        scan = con.execute(
            "WITH ranked AS (SELECT *,row_number() OVER (PARTITION BY job_id "
            "ORDER BY completed_at DESC,rowid DESC) AS rank FROM discovery_checkpoints "
            "WHERE source_id=? AND account=?) "
            "SELECT max(completed_at) AS at,count(*) AS scoped_jobs,sum(candidate_count) AS candidates "
            "FROM ranked WHERE rank=1",
            (source, account),
        ).fetchone()
        latest = con.execute(
            "SELECT json_extract(item.value,'$.job_id') AS job_id,"
            "json_extract(item.value,'$.scan_window') AS window "
            "FROM operation_runs o JOIN json_each(o.summary,'$.results') item "
            "WHERE o.source_id=? AND o.account=? "
            "AND json_extract(item.value,'$.scan_window.kind') <> 'cached' "
            "ORDER BY json_extract(item.value,'$.scan_window.completed_at') DESC LIMIT 1",
            (source, account),
        ).fetchone()
        analysis = con.execute(
            "SELECT max(a.completed_at) AS at,count(*) AS messages FROM analysis_receipts a "
            "JOIN analysis_results r ON r.job_id=a.job_id AND r.message_id=a.message_id "
            "AND r.account=a.account JOIN operation_runs o ON o.id=r.run_id "
            "WHERE a.account=? AND o.source_id=?",
            (account, source),
        ).fetchone()
        writes = con.execute(
            "SELECT max(confirmed_at) AS at,count(*) AS proposals FROM confirmed_writes "
            "WHERE source_id=? AND account=?",
            (source, account),
        ).fetchone()
        pending = con.execute(
            "SELECT o.id,j.job_id,j.state FROM run_jobs j JOIN operation_runs o ON o.id=j.run_id "
            "WHERE o.source_id=? AND o.account=? AND j.state NOT IN ('completed') "
            "ORDER BY o.created_at DESC LIMIT 100",
            (source, account),
        ).fetchall()
        proposals = con.execute(
            "SELECT p.id FROM proposals p JOIN proposal_context c ON c.proposal_id=p.id "
            "JOIN operation_runs o ON o.id=c.run_id "
            "LEFT JOIN analysis_plans a ON a.proposal_id=p.id "
            "WHERE (p.state='pending' OR a.state='applied_unfinished') "
            "AND o.source_id=? AND o.account=? ORDER BY p.created_at DESC LIMIT 100",
            (source, account),
        ).fetchall()
    last_scan = {"job_id": latest["job_id"], **json.loads(latest["window"])} if latest else None
    return {
        "discovery": {
            "last_successful_at": last_scan["completed_at"] if last_scan else scan["at"],
            "latest_window": last_scan,
            "scoped_jobs": scan["scoped_jobs"],
            "candidate_count": scan["candidates"] or 0,
            "coverage": "checkpointed_jobs_only",
        },
        "analysis": {
            "last_completed_at": analysis["at"],
            "completed_messages": analysis["messages"],
        },
        "writes": {"last_confirmed_at": writes["at"], "confirmed_proposals": writes["proposals"]},
        "unfinished_runs": [dict(row) for row in pending],
        "pending_proposal_ids": [row["id"] for row in proposals],
    }
