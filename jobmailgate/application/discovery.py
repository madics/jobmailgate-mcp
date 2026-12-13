"""Durable discovery and explicit analysis checkpoints, independent of delivery."""

import hashlib
import json
import logging
import uuid
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta, timezone
from typing import Any, Callable, Iterator, NamedTuple, ParamSpec, TypeVar, cast

from filelock import FileLock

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
from jobmailgate.adapters.database import atomic_write
from jobmailgate.adapters.discovery_repository import DiscoveryRepository
from jobmailgate.adapters.header_search import query_audiences
from jobmailgate.adapters.scan_repository import ScanKey, ScanRepository
from jobmailgate.domain.records import (
    ActiveCatalogRow,
    AnalysisFactsInput,
    CompletionResult,
    DiscoveryResult,
    HistoryRow,
    RunJobResult,
    SearchPlan,
)
from jobmailgate.domain.windows import since_millis
from jobmailgate.runtime import current as application

repository = DiscoveryRepository()
scans = ScanRepository()
OVERLAP = timedelta(minutes=5)

T = TypeVar("T")
P = ParamSpec("P")


def source_identity() -> str:
    return config.workspace_id(config.BACKEND, config.WORKBOOK, config.SPREADSHEET_ID)


def scan_key(job: Any) -> ScanKey:
    from jobmailgate import header_search

    definition = json.dumps(header_search.queries(job), ensure_ascii=False, separators=(",", ":"))
    fingerprint = hashlib.sha256(
        ("header-v3:" + config.START_DATE + ":" + definition).encode()
    ).hexdigest()
    return ScanKey(source_identity(), mail_cache.account_key(), job["id"], fingerprint)


def automatic_boundary(key: ScanKey, mode: str, scan: str) -> int | None:
    if mode == "reconcile" or scan == "full":
        return None
    checkpoint = scans.checkpoint(key)
    if checkpoint is None:
        return None
    started = datetime.fromisoformat(str(checkpoint["scan_started_at"]))
    boundary = int((started.astimezone(timezone.utc) - OVERLAP).timestamp() * 1000)
    _, floor = scans.history_gap(key)
    return max(boundary, floor) if floor is not None else boundary


class SelectedWindow(NamedTuple):
    kind: str
    since_ms: int | None
    before_ms: int | None = None
    reason: str | None = None


def configured_boundary() -> int | None:
    if not config.START_DATE:
        return None
    return since_millis(
        datetime.combine(date.fromisoformat(config.START_DATE), time.min, timezone.utc).isoformat()
    )


def resolve_window(key: ScanKey, mode: str, plan: SearchPlan) -> SelectedWindow:
    if mode == "cached":
        return SelectedWindow("cached", since_millis(plan.since))
    if plan.backfill_history:
        has_gap, before = scans.history_gap(key)
        if not has_gap and scans.checkpoint(key) is not None:
            return SelectedWindow("skipped", None, reason="no_history_gap")
        return SelectedWindow("backfill", configured_boundary(), before)
    if plan.since:
        return SelectedWindow("explicit", since_millis(plan.since))
    boundary = automatic_boundary(key, mode, plan.scan)
    if boundary is not None:
        return SelectedWindow("incremental", boundary)
    reason = (
        "full_requested"
        if plan.scan == "full" or mode == "reconcile"
        else "missing_matching_checkpoint"
    )
    if not plan.allow_full_scan:
        return SelectedWindow("skipped", None, reason=reason)
    return SelectedWindow("full", configured_boundary(), reason=reason)


def _timestamp(milliseconds: int | None) -> str | None:
    if milliseconds is None:
        return None
    return datetime.fromtimestamp(milliseconds / 1000, timezone.utc).isoformat()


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


def status(run_id: str, *, include_results: bool | None = True) -> DiscoveryResult:
    with scope(run_id):
        work = repository.work(run_id)
        row, jobs = repository.status(run_id)
        saved = (
            json.loads(row["summary"])
            if row["summary"]
            else {"run_id": run_id, "mode": row["mode"], "results": []}
        )
        by_id = {r["job_id"]: r for r in saved["results"]}
        if work is not None:
            from jobmailgate.application.search_worker import observed_state

            failed = [job["job_id"] for job in jobs if job["state"] == "error"]
            skipped = [job["job_id"] for job in jobs if job["state"] == "skipped"]
            remaining = sum(job["discovery_result"] is None for job in jobs)
            saved["search_progress"] = {
                "state": observed_state(run_id, work["state"]),
                "total": len(jobs),
                "succeeded": len(jobs) - remaining - len(failed) - len(skipped),
                "failed": len(failed),
                "skipped": len(skipped),
                "skipped_job_ids": skipped,
                "remaining": remaining,
                "failed_job_ids": failed,
            }
            if include_results:
                by_id = {
                    job["job_id"]: json.loads(job["discovery_result"])
                    for job in jobs
                    if job["discovery_result"]
                }
        if include_results is False or (include_results is None and work is not None):
            saved["results"] = []
            return cast(DiscoveryResult, saved)
        saved["ambiguous_rejection_policy"] = row["rejection_policy"]
        saved["rejection_policy_version"] = row["rejection_policy_version"]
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


def require_discovery_completed(run_id: str) -> None:
    work = repository.work(run_id)
    if work is not None and work["state"] != "completed":
        raise ValueError("Discovery is unfinished. Use get_run_status before reviewing candidates.")


def validate_window(mode: str, since: str, scan: str) -> int | None:
    if (
        scan not in ("auto", "full")
        or (since and scan == "full")
        or (mode == "cached" and scan == "full")
    ):
        raise ValueError("Invalid scan window or cached/full combination.")
    if mode not in ("updates", "reconcile", "cached"):
        raise ValueError("mode must be updates, reconcile or cached.")
    return since_millis(since)


def stage_search(
    job_ids: list[str] | None = None,
    include_statuses: list[str] | None = None,
    exclude_statuses: list[str] | None = None,
    mode: str = "updates",
    since: str = "",
    scan: str = "auto",
    *,
    preview: bool = False,
    allow_full_scan: bool = True,
    seed_checkpoint: bool = False,
    backfill_history: bool = False,
) -> dict[str, Any]:
    cutoff = validate_window(mode, since, scan)
    if backfill_history and not allow_full_scan:
        raise ValueError("Request history backfill separately from strict updates.")
    if seed_checkpoint and (
        cutoff is None or mode != "updates" or cutoff > (since_millis(store.now()) or 0)
    ):
        raise ValueError("seed_checkpoint requires a past or current since in updates mode.")
    if backfill_history and (not job_ids or since or scan != "auto" or mode != "updates"):
        raise ValueError("backfill_history requires job_ids and the default scan and mode.")
    plan = SearchPlan(
        since, scan, config.START_DATE, allow_full_scan, seed_checkpoint, backfill_history
    )
    if job_ids is not None:
        identifiers(job_ids, "job_ids")
    for statuses in (include_statuses, exclude_statuses):
        if statuses is not None and (
            not isinstance(statuses, list)
            or len(statuses) > 500
            or any(not isinstance(value, str) or len(value) > 256 for value in statuses)
        ):
            raise ValueError("Status filters accept up to 500 exact status strings.")
    entries, _ = workbook.refresh()
    requested = set(job_ids) if job_ids is not None else {row["id"] for row in entries}
    if not requested <= {row["id"] for row in entries}:
        raise ValueError("All jobs must belong to the current catalog.")
    included = set(include_statuses) if include_statuses is not None else None
    excluded = set(exclude_statuses or ())
    selected = [
        row["id"]
        for row in entries
        if row["id"] in requested
        and (included is None or row["status"] in included)
        and row["status"] not in excluded
    ]
    if len(selected) > 500:
        raise ValueError("Select at most 500 jobs per run with job IDs or status filters.")
    counts: dict[str, Any] = {
        "catalog_count": len(entries),
        "selected_count": len(selected),
        "excluded_count": len(entries) - len(selected),
    }
    if preview:
        scope = set(selected)
        windows: dict[str, int] = {}
        reasons: dict[str, int] = {}
        for row in entries:
            if row["id"] not in scope:
                continue
            try:
                window = resolve_window(scan_key(row), mode, plan)
            except ValueError:
                window = SelectedWindow("error", None, reason="invalid_search_definition")
            windows[window.kind] = windows.get(window.kind, 0) + 1
            if window.reason:
                reasons[window.reason] = reasons.get(window.reason, 0) + 1
        return {**counts, "state": "preview", "windows": windows, "reasons": reasons}
    run_id = uuid.uuid4().hex
    repository.start_run(
        run_id,
        entries,
        mode,
        source_identity(),
        mail_cache.account_key(),
        selected,
        application().settings.ambiguous_rejection_policy,
        plan=plan,
    )
    return {
        "run_id": run_id,
        "state": "queued" if selected else "completed",
        **counts,
    }


def search_jobs(
    job_ids: list[str], mode: str = "updates", since: str = "", scan: str = "auto"
) -> DiscoveryResult:
    identifiers(job_ids, "job_ids")
    validate_window(mode, since, scan)
    rejection_policy = application().settings.ambiguous_rejection_policy
    run_id = uuid.uuid4().hex
    with metrics.collect() as measurements:
        entries, _ = workbook.refresh()
        if not set(job_ids) <= {job["id"] for job in entries}:
            raise ValueError("All jobs must belong to the current catalog.")
        repository.start_run(
            run_id,
            entries,
            mode,
            source_identity(),
            mail_cache.account_key(),
            job_ids,
            rejection_policy,
        )
        result = execute_search(run_id, entries, job_ids, mode, since, scan, measurements)
    save_search_summary(result)
    return result


def execute_search(
    run_id: str,
    entries: list[ActiveCatalogRow],
    job_ids: list[str],
    mode: str,
    since: str,
    scan: str,
    measurements: dict[str, int | float],
    *,
    durable: bool = False,
    account: str | None = None,
    plan: SearchPlan | None = None,
) -> DiscoveryResult:
    plan = plan or SearchPlan(since, scan, config.START_DATE)
    by_id = {job["id"]: job for job in entries}
    results: list[RunJobResult] = []
    session: dict[str, Any] | None = (
        None
        if mode == "cached" or not job_ids
        else {
            "users": None,
            "queries": {},
            "threads": {},
            "cache_since": None,
            "query_audiences": query_audiences([by_id[jid] for jid in job_ids])
            if durable
            else None,
        }
    )
    with workbook.catalog_scope(entries):
        for jid in job_ids:
            if account is not None and mail_cache.account_key() != account:
                raise ValueError("Gmail authorization changed during discovery.")
            try:
                key = scan_key(by_id[jid])
                config.STATE.mkdir(parents=True, exist_ok=True)
                lock_name = hashlib.sha256(
                    json.dumps([key.source_id, key.account, key.job_id]).encode()
                ).hexdigest()[:32]
                with FileLock(str(config.STATE / ("scan-" + lock_name + ".lock")), timeout=30):
                    window = resolve_window(key, mode, plan)
                    if window.kind == "skipped":
                        skipped: RunJobResult = {
                            "job_id": jid,
                            "state": "skipped",
                            "skip_reason": window.reason or "missing_matching_checkpoint",
                        }
                        with atomic_write():
                            if window.reason == "missing_matching_checkpoint":
                                scans.record_gap(key)
                            repository.save_job_result(run_id, jid, skipped)
                        results.append(skipped)
                        continue
                    known = scans.candidate_ids(key, require_header=True)
                    found: dict[str, Any]
                    effective_since = _timestamp(window.since_ms)
                    started_at = store.now()
                    if mode == "cached":
                        # Previously scoped candidates only; never create a Gmail client.
                        found = {"total": len(known)}
                        allowed = known
                    else:
                        assert session is not None
                        if session["users"] is None:
                            session["users"] = gmail.service().users()
                        start = datetime.fromisoformat(started_at)
                        cache_since = session["cache_since"]
                        # A shared response older than the next run's overlap
                        # could hide mail arriving between the two job scans.
                        if cache_since is None or start - cache_since >= OVERLAP:
                            session["queries"].clear()
                            session["threads"].clear()
                            session["cache_since"] = start
                        found = agent_flow.search(
                            jid,
                            limit=100,
                            _session=session,
                            since_ms=window.since_ms,
                            scope=key,
                            before_ms=window.before_ms,
                        )
                        current = set(found["discovered_ids"])
                        allowed = current | known
                    if account is not None and mail_cache.account_key() != account:
                        raise ValueError("Gmail authorization changed during discovery.")
                    with atomic_write():
                        ids, pending = repository.save_candidates(
                            run_id,
                            jid,
                            mode,
                            key.account,
                            analysis.VERSION,
                            window.since_ms if since or plan.backfill_history else None,
                            allowed,
                            key,
                            before_ms=window.before_ms,
                        )
                        seed = plan.seed_checkpoint and scans.checkpoint(key) is None
                        if (mode != "cached" and not since and window.before_ms is None) or seed:
                            scans.save_success(
                                key,
                                scan_started_at=started_at,
                                lower_bound=effective_since,
                                candidate_ids=current,
                            )
                        if seed and window.since_ms is not None:
                            floor = configured_boundary()
                            if floor is None or floor < window.since_ms:
                                scans.record_gap(key, window.since_ms)
                            else:
                                scans.clear_gap(key)
                        if window.kind in {"full", "backfill"}:
                            scans.clear_gap(key)
                        repository.save_review_scope(
                            run_id,
                            jid,
                            window.since_ms,
                            window.before_ms,
                            set(ids) & (current - known) if mode != "cached" else set(),
                        )
                        summary: RunJobResult = {
                            "job_id": jid,
                            "scan_window": {
                                "kind": window.kind,
                                "since": effective_since,
                                "before": _timestamp(window.before_ms),
                                "started_at": started_at,
                                "completed_at": store.now(),
                            },
                            "total_candidates": found["total"],
                            "new_candidates": len(current - known) if mode != "cached" else 0,
                            "carried_unfinished": len(set(ids) - (current - known))
                            if mode != "cached"
                            else len(ids),
                            "analysis_candidates": len(ids),
                            "pending_proposal_ids": pending,
                            "state": "discovered",
                        }
                        if durable:
                            repository.save_job_result(run_id, jid, summary)
                results.append(summary)
            except Exception as exc:
                if account is not None and mail_cache.account_key() != account:
                    raise
                from jobmailgate.domain.errors import ApplicationError

                if isinstance(exc, (ApplicationError, ValueError)):
                    message = str(exc)
                else:
                    logging.getLogger(__name__).exception(
                        "Discovery failed; trace_id=%s job_id=%s", store.TRACE_ID.get(), jid
                    )
                    message = "Internal error. Inspect the trace log."
                failure: RunJobResult = {"job_id": jid, "state": "error", "error": message}
                with atomic_write():
                    repository.save_error(run_id, jid, message)
                    if durable:
                        repository.save_job_result(run_id, jid, failure)
                results.append(failure)
    unique = repository.unique_count(run_id)
    measurements["unique_messages"] = unique
    state, jobs = repository.status(run_id)
    if durable:
        results = [json.loads(job["discovery_result"]) for job in jobs if job["discovery_result"]]
    result: DiscoveryResult = {
        "run_id": run_id,
        "mode": mode,
        "ambiguous_rejection_policy": state["rejection_policy"],
        "rejection_policy_version": state["rejection_policy_version"],
        "results": results,
        "metrics": measurements,
    }
    return result


def save_search_summary(result: DiscoveryResult, *, background: bool = False) -> None:
    with atomic_write():
        repository.save_summary(result["run_id"], dict(result))
        if background:
            repository.set_work_state(result["run_id"], "completed")
    store.audit("run_discovery_completed", **result)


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
    *,
    analysis_id: str | None = None,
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
            {"analysis_id": analysis_id} if analysis_id else dict(facts),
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
        **({"analysis_id": analysis_id} if analysis_id else {"facts": facts}),
        version=analysis.VERSION,
    )
    return {"run_id": run_id, "job_id": job_id, "state": state, "remaining": len(ids - done)}
