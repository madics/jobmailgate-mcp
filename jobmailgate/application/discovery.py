"""Durable discovery and explicit analysis checkpoints, independent of delivery."""

import json
import logging
import uuid
from contextlib import contextmanager
from typing import Any, Callable, Iterator, ParamSpec, TypeVar, cast

from jobmailgate import (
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
from jobmailgate.adapters.discovery_repository import DiscoveryRepository
from jobmailgate.domain.records import (
    AnalysisFactsInput,
    CompletionResult,
    DiscoveryResult,
    HistoryRow,
    RunJobResult,
)
from jobmailgate.domain.windows import since_millis

repository = DiscoveryRepository()

T = TypeVar("T")
P = ParamSpec("P")


def source_identity() -> str:
    return config.workspace_id(config.BACKEND, config.WORKBOOK, config.SPREADSHEET_ID)


def identifiers(values: object, label: str) -> None:
    if (
        not isinstance(values, list)
        or not 1 <= len(values) <= 500
        or any(not isinstance(x, str) or not x or len(x) > 256 for x in values)
        or len(set(values)) != len(values)
    ):
        raise ValueError(f"{label} must contain 1–500 unique IDs.")


@contextmanager
def scope(run_id: str = "", job_id: str = "") -> Iterator[None]:
    if not run_id:
        with clients.session():
            yield
        return
    row = repository.scope(run_id, job_id)
    if not row:
        raise ValueError("Unknown run or job outside run scope.")
    if row["source_id"] != source_identity() or row["account"] != mail_cache.account_key():
        raise ValueError("Run belongs to another document or Gmail authorization. Start a new run.")
    with clients.session(), workbook.catalog_scope(row["catalog"]):
        yield


def call(
    run_id: str, job_id: str, function: Callable[P, T], *args: P.args, **kwargs: P.kwargs
) -> T:
    with scope(run_id, job_id):
        return function(*args, **kwargs)


def document(run_id: str, client: Any = None) -> dict[str, Any]:
    from jobmailgate import sheets

    row = repository.document(run_id)
    if row:
        if row["document_id"] != config.SPREADSHEET_ID:
            raise ValueError("Run belongs to another document.")
        return dict(json.loads(row["snapshot"]))
    data = sheets.working_data(client)
    repository.save_document(run_id, config.SPREADSHEET_ID, data)
    return data


def history(run_id: str, job_id: str) -> list[HistoryRow]:
    if not run_id or config.BACKEND != "sheets":
        return call(run_id, job_id, workbook.application_history, job_id)
    from jobmailgate import sheets

    with scope(run_id, job_id):
        result: list[HistoryRow] = []
        for sheet in document(run_id)["sheets"]:
            if sheets.managed_name(sheet["properties"]["title"]):
                rows = sheets.sheet_rows(sheet, 8)
                result.extend(
                    {"sheet": sheet["properties"]["title"], "values": dict(zip(rows[0], r))}
                    for r in rows[1:]
                    if r[1] == job_id
                )
        return result


def status(run_id: str) -> DiscoveryResult:
    with scope(run_id):
        row, jobs = repository.status(run_id)
        saved = (
            json.loads(row["summary"])
            if row["summary"]
            else {"run_id": run_id, "mode": row["mode"], "results": []}
        )
        by_id = {r["job_id"]: r for r in saved["results"]}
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
        return cast(DiscoveryResult, saved)


def search_jobs(
    job_ids: list[str], mode: str = "updates", since: str = "", scan: str = "auto"
) -> DiscoveryResult:
    identifiers(job_ids, "job_ids")
    if (
        scan not in ("auto", "full")
        or (since and scan == "full")
        or (mode == "cached" and scan == "full")
    ):
        raise ValueError("Invalid scan window or cached/full combination.")
    lower_bound = since_millis(since)
    if mode not in ("updates", "reconcile", "cached"):
        raise ValueError("mode must be updates, reconcile or cached.")
    run_id = uuid.uuid4().hex
    results: list[RunJobResult] = []
    with metrics.collect() as measurements:
        entries, _ = workbook.refresh()
        by_id = {j["id"]: j for j in entries}
        if any(jid not in by_id for jid in job_ids):
            raise ValueError("All jobs must belong to the current catalog.")
        repository.start_run(
            run_id, entries, mode, source_identity(), mail_cache.account_key(), job_ids
        )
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
                        count = repository.cached_count(mail_cache.account_key(), jid)
                        found = {"total": count}
                    else:
                        found = agent_flow.search(
                            jid, limit=100, _session=session, since_ms=lower_bound
                        )
                    ids, pending = repository.save_candidates(
                        run_id, jid, mode, mail_cache.account_key(), analysis.VERSION, lower_bound
                    )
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
                    from jobmailgate.domain.errors import ApplicationError

                    if isinstance(exc, (ApplicationError, ValueError)):
                        message = str(exc)
                    else:
                        logging.getLogger(__name__).exception(
                            "Discovery failed; trace_id=%s job_id=%s", store.TRACE_ID.get(), jid
                        )
                        message = "Internal error. Inspect the trace log."
                    repository.save_error(run_id, jid, message)
                    results.append({"job_id": jid, "state": "error", "error": message})
        unique = repository.unique_count(run_id)
        measurements["unique_messages"] = unique
    result: DiscoveryResult = {
        "run_id": run_id,
        "mode": mode,
        "results": results,
        "metrics": measurements,
    }
    repository.save_summary(run_id, dict(result))
    store.audit("run_discovery_completed", **result)
    return result


def list_headers(
    run_id: str, job_id: str, offset: int = 0, limit: int = 50, only_unread: bool = False
) -> dict[str, Any]:
    agent_flow._page(offset, limit)
    with scope(run_id, job_id):
        selected = repository.candidate_ids(run_id, job_id)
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
    outcome: str,
    note: str = "",
    facts_json: str = "",
) -> CompletionResult:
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
        ids, applied = repository.begin_analysis(
            run_id, job_id, message_ids, mail_cache.account_key()
        )
        if outcome == "proposal_created" and not applied:
            raise ValueError(
                "Apply the proposal successfully before completing with proposal_created."
            )
        facts: AnalysisFactsInput = {}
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
        state, done = repository.finish_analysis(
            run_id,
            job_id,
            message_ids,
            mail_cache.account_key(),
            outcome,
            note,
            dict(facts),
            analysis.VERSION,
            ids,
        )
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
