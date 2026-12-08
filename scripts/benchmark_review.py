"""Compare equivalent individual and batch reviews with synthetic Excel and Gmail."""

import asyncio
import json
import sys
import time
from pathlib import Path

from jobmailgate import runs
from jobmailgate.mcp_server import create_server


async def measure(grouped: bool, jobs: list[str]) -> dict[str, object]:
    server = create_server("v2")
    calls = 0
    payload_bytes = 0

    async def call(tool, **args):
        nonlocal calls, payload_bytes
        response = await server.call_tool(tool, args)
        data = response.structuredContent
        assert not response.isError, data
        calls += 1
        business = {key: value for key, value in data.items() if key not in {"trace", "trace_id"}}
        payload_bytes += len(json.dumps([args, business], ensure_ascii=False).encode())
        return business

    started = time.perf_counter()
    discovery = await call("search_jobs", job_ids=jobs)
    run_id = discovery["run_id"]
    if grouped:
        review = (await call("get_review_batch", run_id=run_id))["candidates"]
        assert {h["job_id"] for h in review} == set(jobs)
    items = []
    proposals = []
    for job_id in jobs:
        if not grouped:
            headers = await call("search_job", run_id=run_id, job_id=job_id)
            assert len(headers["candidates"]) == 1
        await call("read_candidate_messages", run_id=run_id, job_id=job_id, message_ids=["m1"])
        facts = {"id": "new-application", "applied_date": "2023-11-14", "sources": ["m1"]}
        assignment = {"message_ids": ["m1"], "label": "Synthetic application"}
        if grouped:
            items.append(
                {
                    "request_id": job_id,
                    "job_id": job_id,
                    "message_ids": ["m1"],
                    "assignments": [{**assignment, "case_key": facts["id"]}],
                    "facts": {"cases": [facts]},
                    "changes": {"cases": [facts]},
                }
            )
        else:
            assigned = await call(
                "assign_candidate_messages", job_id=job_id, run_id=run_id, **assignment
            )
            facts["id"] = assigned["case_id"]
            prepared = await call(
                "propose_changes", job_id=job_id, run_id=run_id, proposal={"cases": [facts]}
            )
            proposals.append(prepared["proposal_id"])
            items.append({"job_id": job_id, "facts": {"cases": [facts]}})
    if grouped:
        prepared = await call("prepare_analysis_batch", run_id=run_id, items=items)
        assert all(row["state"] == "prepared" for row in prepared["results"]), prepared
        proposals = [row["proposal_id"] for row in prepared["results"]]
    applied = await call("apply_changes", proposal_ids=proposals)
    assert all(row["state"] == "applied" for row in applied["results"]), applied
    if grouped:
        assert all(row["analysis_state"] == "completed" for row in applied["results"]), applied
    else:
        for item in items:
            await call(
                "complete_job_analysis",
                run_id=run_id,
                job_id=item["job_id"],
                message_ids=["m1"],
                outcome="proposal_created",
                facts=item["facts"],
            )
    elapsed = (time.perf_counter() - started) * 1000
    assert all(row["state"] == "completed" for row in runs.status(run_id)["results"])
    saved = []
    for job_id in jobs:
        rows = runs.history(run_id, job_id)
        assert len(rows) == 1 and rows[0]["sheet"] == "Prijave"
        values = rows[0]["values"]
        saved.append({k: v for k, v in values.items() if k not in {"ID prijave", "ID oglasa"}})
    return {
        "workflow": "batch" if grouped else "individual",
        "tool_calls": calls,
        "business_payload_bytes": payload_bytes,
        "elapsed_ms": round(elapsed, 1),
        "saved": saved,
    }


def main() -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
    from helpers.gmail import AgentFixture

    from jobmailgate.tracing import token_counter

    token_counter()
    results = []
    for grouped in (False, True):
        fixture = AgentFixture()
        fixture.setUp()
        try:
            results.append(asyncio.run(measure(grouped, [job["id"] for job in fixture.jobs])))
        finally:
            fixture.tearDown()
    assert results[0].pop("saved") == results[1].pop("saved")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
