"""SQLite operations for discovery runs and analysis checkpoints."""

import json
from typing import Any, cast

from jobmailgate import store
from jobmailgate.adapters import sql
from jobmailgate.adapters.scan_repository import ScanKey
from jobmailgate.domain.records import ActiveCatalogRow, RunJobResult, RunScope, SearchPlan


class DiscoveryRepository:
    def scope(self, run_id: str, job_id: str) -> RunScope | None:
        with store.connection() as con:
            row = con.execute(sql.DISCOVERY_SCOPE_SELECT, (run_id,)).fetchone()
            member = (
                not job_id or con.execute(sql.DISCOVERY_SCOPE_SELECT_2, (run_id, job_id)).fetchone()
            )
            if not row or not member:
                return None
            return {
                "source_id": row["source_id"],
                "account": row["account"],
                "catalog": cast(list[ActiveCatalogRow], json.loads(row["catalog"])),
            }

    def document(self, run_id: str) -> dict[str, Any] | None:
        with store.connection() as con:
            row = con.execute(sql.DISCOVERY_DOCUMENT_SELECT, (run_id,)).fetchone()
            return dict(row) if row else None

    def save_document(self, run_id: str, document_id: str, data: dict[str, Any]) -> None:
        with store.connection(write=True) as con:
            con.execute(sql.DISCOVERY_DOCUMENT_INSERT, (run_id, document_id, json.dumps(data)))

    def status(self, run_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        with store.connection() as con:
            row = con.execute(sql.DISCOVERY_STATUS_SELECT, (run_id,)).fetchone()
            jobs = con.execute(sql.DISCOVERY_STATUS_SELECT_2, (run_id,)).fetchall()
            return dict(row), [dict(job) for job in jobs]

    def start_run(
        self,
        run_id: str,
        entries: list[ActiveCatalogRow],
        mode: str,
        source_id: str,
        account: str,
        job_ids: list[str],
        rejection_policy: str,
        *,
        plan: SearchPlan | None = None,
    ) -> None:
        with store.connection(write=True) as con:
            con.execute(
                sql.DISCOVERY_SEARCH_JOBS_INSERT,
                (
                    run_id,
                    json.dumps(entries),
                    mode,
                    store.now(),
                    source_id,
                    account,
                    rejection_policy,
                    1,
                ),
            )
            con.executemany(sql.DISCOVERY_SEARCH_JOBS_INSERT_2, [(run_id, jid) for jid in job_ids])
            if plan is not None:
                con.execute(
                    sql.DISCOVERY_WORK_INSERT,
                    (
                        run_id,
                        plan.since,
                        plan.scan,
                        "queued" if job_ids else "completed",
                        len(entries),
                        len(job_ids),
                        plan.start_date,
                        json.dumps(
                            {
                                "allow_full_scan": plan.allow_full_scan,
                                "seed_checkpoint": plan.seed_checkpoint,
                                "backfill_history": plan.backfill_history,
                            }
                        ),
                    ),
                )

    def cached_count(self, account: str, job_id: str) -> int:
        with store.connection() as con:
            return int(
                con.execute(sql.DISCOVERY_SEARCH_JOBS_SELECT, (account, job_id)).fetchone()[0]
            )

    def work(self, run_id: str) -> dict[str, Any] | None:
        with store.connection() as con:
            row = con.execute(sql.DISCOVERY_WORK_SELECT, (run_id,)).fetchone()
            return dict(row) if row else None

    def set_work_state(self, run_id: str, state: str, *, retry_failed: bool = False) -> None:
        with store.connection(write=True) as con:
            if retry_failed:
                con.execute(sql.DISCOVERY_WORK_RESET_FAILED, (run_id,))
            con.execute(sql.DISCOVERY_WORK_STATE, (state, run_id))

    def save_job_result(self, run_id: str, job_id: str, result: RunJobResult) -> None:
        with store.connection(write=True) as con:
            con.execute(sql.DISCOVERY_WORK_JOB_RESULT, (json.dumps(result), run_id, job_id))
            if result["state"] == "skipped":
                con.execute(sql.DISCOVERY_JOB_SKIP, (run_id, job_id))

    def active_work(self, source_id: str, account: str) -> list[dict[str, Any]]:
        with store.connection() as con:
            return [
                dict(row) for row in con.execute(sql.DISCOVERY_WORK_ACTIVE, (source_id, account))
            ]

    def latest_work(self, source_id: str, account: str) -> dict[str, Any] | None:
        with store.connection() as con:
            row = con.execute(sql.DISCOVERY_WORK_LATEST, (source_id, account)).fetchone()
            return dict(row) if row else None

    def save_candidates(
        self,
        run_id: str,
        job_id: str,
        mode: str,
        account: str,
        version: int,
        since_ms: int | None = None,
        allowed_ids: set[str] | None = None,
        scope: ScanKey | None = None,
        before_ms: int | None = None,
    ) -> tuple[list[str], list[str]]:
        with store.connection(write=True) as con:
            if scope is None:
                rows = con.execute(
                    sql.DISCOVERY_SEARCH_JOBS_SELECT_2,
                    (job_id, mode, account, mode, account, version),
                ).fetchall()
            else:
                rows = con.execute(
                    "SELECT p.message_id,json_extract(p.header,'$.metadata.internal_date') AS timestamp "
                    "FROM candidate_provenance p WHERE p.job_id=? AND p.source_id=? AND p.account=? "
                    "AND p.header IS NOT NULL AND NOT EXISTS (SELECT 1 FROM messages m WHERE "
                    "m.job_id=p.job_id AND m.message_id=p.message_id AND m.state='rejected') "
                    "AND (?='reconcile' OR NOT EXISTS (SELECT 1 FROM analysis_receipts v "
                    "JOIN analysis_results a USING (job_id,message_id,account) "
                    "JOIN operation_runs r ON r.id=a.run_id WHERE r.source_id=p.source_id AND "
                    "v.job_id=p.job_id AND v.message_id=p.message_id AND v.account=p.account "
                    "AND v.version=? AND a.outcome IN ('no_change','proposal_created')))",
                    (job_id, scope.source_id, scope.account, mode, version),
                ).fetchall()
            ids = [r["message_id"] for r in rows]
            if allowed_ids is not None:
                ids = [mid for mid in ids if mid in allowed_ids]
            if since_ms is not None or before_ms is not None:
                timestamps = (
                    {r["message_id"]: r["timestamp"] for r in rows}
                    if scope is not None
                    else {
                        row["message_id"]: json.loads(row["metadata"]).get("internal_date")
                        for row in con.execute(
                            "SELECT message_id,metadata FROM header_candidates WHERE job_id=?",
                            (job_id,),
                        )
                    }
                )
                ids = [
                    mid
                    for mid in ids
                    if timestamps.get(mid)
                    and (since_ms is None or int(timestamps[mid]) >= since_ms)
                    and (before_ms is None or int(timestamps[mid]) < before_ms)
                ]
            if mode == "reconcile":
                con.executemany(
                    sql.DISCOVERY_SEARCH_JOBS_DELETE, [(job_id, mid, account) for mid in ids]
                )
            con.execute(sql.DISCOVERY_SEARCH_JOBS_UPDATE, (json.dumps(ids), run_id, job_id))
            pending = [r["id"] for r in con.execute(sql.DISCOVERY_SEARCH_JOBS_SELECT_3, (job_id,))]
            return ids, pending

    def save_error(self, run_id: str, job_id: str, message: str) -> None:
        with store.connection(write=True) as con:
            con.execute(sql.DISCOVERY_SEARCH_JOBS_UPDATE_2, (message, run_id, job_id))

    def save_review_scope(
        self,
        run_id: str,
        job_id: str,
        since_ms: int | None,
        before_ms: int | None,
        new_ids: set[str],
    ) -> None:
        with store.connection(write=True) as con:
            con.execute(
                sql.DISCOVERY_REVIEW_SCOPE,
                (
                    json.dumps({"since_ms": since_ms, "before_ms": before_ms}),
                    json.dumps(sorted(new_ids)),
                    run_id,
                    job_id,
                ),
            )

    def unique_count(self, run_id: str) -> int:
        with store.connection() as con:
            return int(con.execute(sql.DISCOVERY_SEARCH_JOBS_SELECT_4, (run_id,)).fetchone()["n"])

    def save_summary(self, run_id: str, result: dict[str, Any]) -> None:
        with store.connection(write=True) as con:
            con.execute(sql.DISCOVERY_SEARCH_JOBS_UPDATE_3, (json.dumps(result), run_id))

    def candidate_ids(self, run_id: str, job_id: str) -> set[str]:
        with store.connection() as con:
            row = con.execute(sql.DISCOVERY_LIST_HEADERS_SELECT, (run_id, job_id)).fetchone()
            return set(json.loads(row["candidate_ids"]))

    def begin_analysis(
        self, run_id: str, job_id: str, message_ids: list[str], account: str
    ) -> tuple[set[str], bool]:
        with store.connection(write=True) as con:
            row = con.execute(sql.DISCOVERY_COMPLETE_SELECT, (run_id, job_id)).fetchone()
            ids = set(json.loads(row["candidate_ids"]))
            if row["state"] == "error" or not set(message_ids) <= ids:
                raise ValueError("Analysis must refer to successfully discovered run candidates.")
            applied = bool(
                con.execute(sql.DISCOVERY_COMPLETE_SELECT_2, (run_id, job_id)).fetchone()
            )
            con.executemany(
                sql.DISCOVERY_COMPLETE_DELETE, [(job_id, mid, account) for mid in message_ids]
            )
            if message_ids:
                con.execute(sql.DISCOVERY_COMPLETE_UPDATE, (run_id, job_id))
            return ids, applied

    def finish_analysis(
        self,
        run_id: str,
        job_id: str,
        message_ids: list[str],
        account: str,
        outcome: str,
        note: str,
        facts: dict[str, Any],
        version: int,
        ids: set[str],
    ) -> tuple[str, set[str]]:
        with store.connection(write=True) as con:
            for mid in message_ids:
                con.execute(
                    sql.DISCOVERY_COMPLETE_INSERT,
                    (job_id, mid, outcome, note, run_id, store.now(), account),
                )
                if outcome != "needs_attention":
                    con.execute(
                        sql.DISCOVERY_COMPLETE_INSERT_2,
                        (
                            job_id,
                            mid,
                            account,
                            version,
                            json.dumps(facts, ensure_ascii=False),
                            store.now(),
                        ),
                    )
            done = {
                r["message_id"]
                for r in con.execute(sql.DISCOVERY_COMPLETE_SELECT_3, (job_id, account, version))
            }
            state = (
                "needs_attention"
                if outcome == "needs_attention"
                else "completed"
                if ids <= done
                else "pending"
            )
            con.execute(sql.DISCOVERY_COMPLETE_UPDATE_2, (state, run_id, job_id))
            return state, done
