"""Run explicitly requested discovery outside the MCP request lifecycle."""

import json
import logging
from contextvars import Context, copy_context
from queue import Queue
from threading import Lock, Thread
from typing import Any

from filelock import FileLock, Timeout

from jobmailgate import clients, config, metrics
from jobmailgate.application import discovery
from jobmailgate.domain.records import SearchPlan

repository = discovery.repository
_queue: Queue[tuple[Context, str, FileLock]] = Queue()
_startup = Lock()
_worker: Thread | None = None
_LOG = logging.getLogger(__name__)


def _lock(run_id: str) -> FileLock:
    return FileLock(str(config.STATE / f"discovery-{run_id}.lock"), thread_local=False)


def observed_state(run_id: str, state: str) -> str:
    if state not in {"queued", "running"}:
        return state
    try:
        with _lock(run_id).acquire(timeout=0):
            # A worker may have finished since the caller obtained its snapshot.
            work = repository.work(run_id)
            if work and work["state"] != state:
                return state
            return "interrupted"
    except Timeout:
        return state


def _execute(run_id: str) -> None:
    clients.CURRENT.set(None)
    metrics.CURRENT.set(None)
    try:
        with discovery.scope(run_id):
            scope = repository.scope(run_id, "")
            assert scope is not None
            work = repository.work(run_id)
            assert work is not None
            if work["start_date"] != config.START_DATE:
                raise ValueError("Configured start date changed. Start a new run.")
            metadata, jobs = repository.status(run_id)
            remaining = [job["job_id"] for job in jobs if job["discovery_result"] is None]
            repository.set_work_state(run_id, "running")
            with metrics.collect() as measurements:
                result = discovery.execute_search(
                    run_id,
                    scope["catalog"],
                    remaining,
                    metadata["mode"],
                    work["since"],
                    work["scan"],
                    measurements,
                    durable=True,
                    account=scope["account"],
                    plan=SearchPlan(
                        work["since"],
                        work["scan"],
                        work["start_date"],
                        **json.loads(work["options"]),
                    ),
                )
            discovery.save_search_summary(result, background=True)
    except Exception:
        _LOG.exception("Background discovery interrupted for run %s", run_id)
        work = repository.work(run_id)
        if work and work["state"] != "completed":
            repository.set_work_state(run_id, "interrupted")


def _drain() -> None:
    while True:
        context, run_id, lease = _queue.get()
        try:
            context.run(_execute, run_id)
        except Exception:
            _LOG.exception("Could not record interruption for run %s", run_id)
        finally:
            lease.release()
            _queue.task_done()


def _enqueue(run_id: str, lease: FileLock) -> None:
    global _worker
    with _startup:
        if _worker is None or not _worker.is_alive():
            _worker = Thread(target=_drain, name="jobmailgate-discovery", daemon=True)
            _worker.start()
        _queue.put((copy_context(), run_id, lease))


def schedule(run_id: str, *, retry_failed: bool = False) -> str:
    # Validate ownership and resolve a server-issued ID before accessing its lock file.
    with discovery.scope(run_id):
        work = repository.work(run_id)
        if work is None:
            raise ValueError("This run was created by a synchronous search.")
        if work["start_date"] != config.START_DATE:
            raise ValueError("Configured start date changed. Start a new run.")
        if work["state"] == "completed" and not retry_failed:
            return "completed"
        lease = _lock(run_id)
        try:
            lease.acquire(timeout=0)
        except Timeout:
            latest = repository.work(run_id)
            assert latest is not None
            return str(latest["state"])
        handed_off = False
        try:
            work = repository.work(run_id)
            assert work is not None
            _, jobs = repository.status(run_id)
            if (
                not any(
                    job["discovery_result"] is None or (retry_failed and job["state"] == "error")
                    for job in jobs
                )
                and work["state"] == "completed"
            ):
                return "completed"
            repository.set_work_state(run_id, "queued", retry_failed=retry_failed)
            _enqueue(run_id, lease)
            handed_off = True
            return "queued"
        finally:
            if not handed_off:
                lease.release()


def active_runs(source_id: str, account: str) -> list[dict[str, Any]]:
    return [
        {"run_id": row["run_id"], "state": observed_state(row["run_id"], row["state"])}
        for row in repository.active_work(source_id, account)
    ]


def latest_run(source_id: str, account: str) -> dict[str, Any] | None:
    row = repository.latest_work(source_id, account)
    if row is None:
        return None
    return {"run_id": row["run_id"], "state": observed_state(row["run_id"], row["state"])}
