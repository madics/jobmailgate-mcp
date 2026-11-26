"""Durable discovery and explicit analysis checkpoints, independent of delivery."""

import json
import logging
import uuid
from contextlib import contextmanager
from typing import Any, Callable, Iterator, TypeVar

from jobtracker import (
    agent_flow,
    analysis,
    clients,
    config,
    gmail,
    mail_cache,
    metrics,
    store,
    workbook,
)
from jobtracker.adapters import sql

T = TypeVar("T")


def source_identity() -> str:
    return config.workspace_id(config.BACKEND, config.WORKBOOK, config.SPREADSHEET_ID)


def identifiers(values: Any, label: Any) -> None:
    if (
        not isinstance(values, list)
        or not 1 <= len(values) <= 500
        or any(not isinstance(x, str) or not x or len(x) > 256 for x in values)
        or len(set(values)) != len(values)
    ):
        raise ValueError(f"{label} must contain 1–500 unique IDs.")


@contextmanager
def scope(run_id: str = "", job_id: str = "") -> Iterator[Any]:
    if not run_id:
        with clients.session():
            yield
        return
    with store.connection() as con:
        row = con.execute(sql.DISCOVERY_SCOPE_SELECT, (run_id,)).fetchone()
        member = (
            con.execute(sql.DISCOVERY_SCOPE_SELECT_2, (run_id, job_id)).fetchone()
            if job_id
            else True
        )
    if not row or not member:
        raise ValueError("Unknown run or job outside run scope.")
    if row["source_id"] != source_identity() or row["account"] != mail_cache.account_key():
        raise ValueError("Run belongs to another document or Gmail authorization. Start a new run.")
    with clients.session(), workbook.catalog_scope(json.loads(row["catalog"])):
        yield


def call(run_id: str, job_id: str, function: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    with scope(run_id, job_id):
        return function(*args, **kwargs)


def document(run_id: str, client: Any = None) -> dict[str, Any]:
    from jobtracker import sheets

    with store.connection() as con:
        row = con.execute(sql.DISCOVERY_DOCUMENT_SELECT, (run_id,)).fetchone()
    if row:
        if row["document_id"] != config.SPREADSHEET_ID:
            raise ValueError("Run belongs to another document.")
        return dict(json.loads(row["snapshot"]))
    data = sheets.working_data(client)
    with store.connection(write=True) as con:
        con.execute(
            sql.DISCOVERY_DOCUMENT_INSERT, (run_id, config.SPREADSHEET_ID, json.dumps(data))
        )
    return data


def history(run_id: str, job_id: str) -> list[dict[str, Any]]:
    if not run_id or config.BACKEND != "sheets":
        return call(run_id, job_id, workbook.application_history, job_id)
    from jobtracker import sheets

    with scope(run_id, job_id):
        result: list[dict[str, Any]] = []
        for sheet in document(run_id)["sheets"]:
            if sheets.managed_name(sheet["properties"]["title"]):
                rows = sheets.sheet_rows(sheet, 8)
                result.extend(
                    {"sheet": sheet["properties"]["title"], "values": dict(zip(rows[0], r))}
                    for r in rows[1:]
                    if r[1] == job_id
                )
        return result


def status(run_id: str) -> dict[str, Any]:
    with scope(run_id), store.connection() as con:
        row = con.execute(sql.DISCOVERY_STATUS_SELECT, (run_id,)).fetchone()
        saved = (
            json.loads(row["summary"])
            if row["summary"]
            else {"run_id": run_id, "mode": row["mode"], "results": []}
        )
        by_id = {r["job_id"]: r for r in saved["results"]}
        jobs = con.execute(sql.DISCOVERY_STATUS_SELECT_2, (run_id,)).fetchall()
        saved["results"] = [
            {
                **by_id.get(
                    j["job_id"],
                    {
                        "job_id": j["job_id"],
                        "analysis_candidates": len(json.loads(j["candidate_ids"])),
                    },
                ),
                "state": j["state"],
                **({"error": j["error"]} if j["error"] else {}),
            }
            for j in jobs
        ]
        return saved


def search_jobs(job_ids: list[str], mode: str = "updates") -> dict[str, Any]:
    identifiers(job_ids, "job_ids")
    if mode not in ("updates", "reconcile", "cached"):
        raise ValueError("mode must be updates, reconcile or cached.")
    run_id = uuid.uuid4().hex
    results = []
    with metrics.collect() as measurements:
        entries, _ = workbook.refresh()
        by_id = {j["id"]: j for j in entries}
        if any(jid not in by_id for jid in job_ids):
            raise ValueError("All jobs must belong to the current catalog.")
        with store.connection(write=True) as con:
            con.execute(
                sql.DISCOVERY_SEARCH_JOBS_INSERT,
                (
                    run_id,
                    json.dumps(entries),
                    mode,
                    store.now(),
                    source_identity(),
                    mail_cache.account_key(),
                ),
            )
            con.executemany(sql.DISCOVERY_SEARCH_JOBS_INSERT_2, [(run_id, jid) for jid in job_ids])
        session = (
            None
            if mode == "cached"
            else {"users": gmail.service().users(), "queries": {}, "threads": {}}
        )
        with workbook.catalog_scope(entries):
            for jid in job_ids:
                try:
                    if mode == "cached":
                        # Previously scoped candidates only; never create a Gmail client.
                        with store.connection() as con:
                            count = con.execute(
                                sql.DISCOVERY_SEARCH_JOBS_SELECT, (mail_cache.account_key(), jid)
                            ).fetchone()[0]
                        found = {"total": count}
                    else:
                        found = agent_flow.search(jid, limit=100, _session=session)
                    with store.connection(write=True) as con:
                        rows = con.execute(
                            sql.DISCOVERY_SEARCH_JOBS_SELECT_2,
                            (
                                jid,
                                mode,
                                mail_cache.account_key(),
                                mode,
                                mail_cache.account_key(),
                                analysis.VERSION,
                            ),
                        ).fetchall()
                        ids = [r["message_id"] for r in rows]
                        if mode == "reconcile":
                            con.executemany(
                                sql.DISCOVERY_SEARCH_JOBS_DELETE,
                                [(jid, mid, mail_cache.account_key()) for mid in ids],
                            )
                        con.execute(
                            sql.DISCOVERY_SEARCH_JOBS_UPDATE, (json.dumps(ids), run_id, jid)
                        )
                        pending = [
                            r["id"] for r in con.execute(sql.DISCOVERY_SEARCH_JOBS_SELECT_3, (jid,))
                        ]
                    results.append(
                        {
                            "job_id": jid,
                            "total_candidates": found["total"],
                            "analysis_candidates": len(ids),
                            "pending_proposal_ids": pending,
                            "state": "discovered",
                        }
                    )
                except Exception as exc:
                    from jobtracker.domain.errors import ApplicationError

                    if isinstance(exc, (ApplicationError, ValueError)):
                        message = str(exc)
                    else:
                        logging.getLogger(__name__).exception(
                            "Discovery failed; trace_id=%s job_id=%s", store.TRACE_ID.get(), jid
                        )
                        message = "Internal error. Inspect the trace log."
                    with store.connection(write=True) as con:
                        con.execute(sql.DISCOVERY_SEARCH_JOBS_UPDATE_2, (message, run_id, jid))
                    results.append({"job_id": jid, "state": "error", "error": message})
        with store.connection() as con:
            unique = con.execute(sql.DISCOVERY_SEARCH_JOBS_SELECT_4, (run_id,)).fetchone()["n"]
        measurements["unique_messages"] = unique
    result = {"run_id": run_id, "mode": mode, "results": results, "metrics": measurements}
    with store.connection(write=True) as con:
        con.execute(sql.DISCOVERY_SEARCH_JOBS_UPDATE_3, (json.dumps(result), run_id))
    store.audit("run_discovery_completed", **result)
    return result


def list_headers(
    run_id: str, job_id: str, offset: int = 0, limit: int = 50, only_unread: bool = False
) -> dict[str, Any]:
    agent_flow._page(offset, limit)
    with scope(run_id, job_id):
        with store.connection() as con:
            row = con.execute(sql.DISCOVERY_LIST_HEADERS_SELECT, (run_id, job_id)).fetchone()
        selected = set(json.loads(row["candidate_ids"]))
        # Existing paginator remains authoritative for manual rejections and delivery state.
        all_headers: list[dict[str, Any]] = []
        page = 0
        while True:
            response = agent_flow.list_headers(job_id, page, 100, only_unread)
            all_headers.extend(x for x in response["candidates"] if x["metadata"]["id"] in selected)
            if response["next_offset"] is None:
                break
            page = response["next_offset"]
        total = len(all_headers)
        return {
            "run_id": run_id,
            "job_id": job_id,
            "total": total,
            "candidates": all_headers[offset : offset + limit],
            "next_offset": offset + limit if offset + limit < total else None,
        }


def complete(
    run_id: str,
    job_id: str,
    message_ids: list[str],
    outcome: Any,
    note: str = "",
    facts_json: str = "",
) -> dict[str, Any]:
    if outcome not in ("no_change", "proposal_created", "needs_attention"):
        raise ValueError("Invalid analysis outcome.")
    if not isinstance(note, str) or len(note) > 4000:
        raise ValueError("Invalid analysis note.")
    if (
        not isinstance(message_ids, list)
        or len(message_ids) != len(set(message_ids))
        or any(not isinstance(x, str) for x in message_ids)
    ):
        raise ValueError("message_ids must be unique message IDs.")
    with scope(run_id, job_id):
        with store.connection(write=True) as con:
            row = con.execute(sql.DISCOVERY_COMPLETE_SELECT, (run_id, job_id)).fetchone()
            ids = set(json.loads(row["candidate_ids"]))
            if row["state"] == "error" or not set(message_ids) <= ids:
                raise ValueError("Analysis must refer to successfully discovered run candidates.")
            applied = con.execute(sql.DISCOVERY_COMPLETE_SELECT_2, (run_id, job_id)).fetchone()
            # An interrupted or rejected new analysis must not inherit an old receipt.
            con.executemany(
                sql.DISCOVERY_COMPLETE_DELETE,
                [(job_id, mid, mail_cache.account_key()) for mid in message_ids],
            )
            if message_ids:
                con.execute(sql.DISCOVERY_COMPLETE_UPDATE, (run_id, job_id))
        if outcome == "proposal_created" and not applied:
            raise ValueError(
                "Apply the proposal successfully before completing with proposal_created."
            )
        facts = {}
        if message_ids and outcome != "needs_attention":
            try:
                parsed = json.loads(facts_json)
            except (ValueError, TypeError) as exc:
                raise ValueError(
                    "facts_json is required: save relevant dates/sources even when status is unchanged."
                ) from exc
            saved = (
                history(run_id, job_id) if isinstance(parsed, dict) and parsed.get("cases") else []
            )
            facts = analysis.validate(job_id, message_ids, facts_json, saved)
        with store.connection(write=True) as con:
            for mid in message_ids:
                con.execute(
                    sql.DISCOVERY_COMPLETE_INSERT,
                    (job_id, mid, outcome, note, run_id, store.now(), mail_cache.account_key()),
                )
                if outcome != "needs_attention":
                    con.execute(
                        sql.DISCOVERY_COMPLETE_INSERT_2,
                        (
                            job_id,
                            mid,
                            mail_cache.account_key(),
                            analysis.VERSION,
                            json.dumps(facts, ensure_ascii=False),
                            store.now(),
                        ),
                    )
            done = {
                r["message_id"]
                for r in con.execute(
                    sql.DISCOVERY_COMPLETE_SELECT_3,
                    (job_id, mail_cache.account_key(), analysis.VERSION),
                )
            }
            state = "completed" if ids <= done else "pending"
            if outcome == "needs_attention":
                state = "needs_attention"
            con.execute(sql.DISCOVERY_COMPLETE_UPDATE_2, (state, run_id, job_id))
    store.audit(
        "analysis_completed",
        run_id=run_id,
        job_id=job_id,
        message_ids=message_ids,
        outcome=outcome,
        note=note,
        facts=facts,
        version=analysis.VERSION,
    )
    return {"run_id": run_id, "job_id": job_id, "state": state, "remaining": len(ids - done)}
