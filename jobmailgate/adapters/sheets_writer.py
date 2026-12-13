"""Provider-specific writes and recovery; no transport handlers."""

import copy
import json
import logging
import uuid
from typing import Any

from jobmailgate import config, metrics, proposals, sheets, store, workbook
from jobmailgate.adapters.sheets import status_data
from jobmailgate.application.catalog import CATALOG
from jobmailgate.application.writes import load_proposals
from jobmailgate.domain.errors import ConflictError, UncertainWriteError

MAX_BYTES = 1024 * 1024


def status_only(payload: Any) -> bool:
    return bool(payload.get("job_status") and not payload["cases"])


def saved_baseline(row: dict[str, Any]) -> dict[str, Any]:
    baseline: dict[str, Any] = json.loads(row["relevant"])
    baseline.pop("status_row", None)
    return baseline


def locate(data: Any, job: Any) -> dict[str, Any]:
    matches = [
        r
        for r in sheets.rows(data)
        if all(workbook.norm(r[k]) == workbook.norm(job[k]) for k in ("company", "title", "url"))
    ]
    if len(matches) != 1:
        raise ConflictError("Job identity is missing or duplicated in the current document.")
    return dict(matches[0], id=job["id"])


def relevant(data: Any, job: Any, payload: Any) -> dict[str, Any]:
    current = locate(data, job)
    main = sheets.main_sheet(data)
    ids = {c["id"] for c in payload["cases"]}
    result = {
        "document_id": config.SPREADSHEET_ID,
        "sheet_id": main["properties"]["sheetId"],
        "identity": [workbook.norm(current[k]) for k in ("company", "title", "url")],
        "header": sheets.sheet_rows(main, 4)[0],
        "records": {},
    }
    if payload.get("job_status"):
        result["status"] = (
            sheets.cell_map(main).get((current["row"] - 1, 3), {}).get("userEnteredValue", {})
        )
    for s in data["sheets"]:
        if sheets.managed_name(s["properties"]["title"]):
            records = sheets.sheet_rows(s, 8)
            selected = [r for r in records[1:] if r[0] in ids]
            if selected:
                result["records"][str(s["properties"]["sheetId"])] = {
                    "name": s["properties"]["title"],
                    "header": records[0],
                    "rows": sorted(selected, key=lambda r: str(r[0])),
                }
    return result


def advance(data: Any, plan: Any) -> Any:
    """Simulate value/structure changes so later jobs allocate distinct append rows."""
    by_id = {s["properties"]["sheetId"]: s for s in data["sheets"]}
    for req in plan["requests"]:
        if "addSheet" in req:
            props = copy.deepcopy(req["addSheet"]["properties"])
            s = {"properties": props, "data": []}
            data["sheets"].append(s)
            by_id[props["sheetId"]] = s
        elif "appendDimension" in req:
            q = req["appendDimension"]
            by_id[q["sheetId"]]["properties"]["gridProperties"]["rowCount"] += q["length"]
    for write in plan["writes"]:
        by_id[write["sheet_id"]].setdefault("data", []).append(
            {
                "startRow": write["row"],
                "startColumn": write["column"],
                "rowData": [
                    {"values": [{"userEnteredValue": copy.deepcopy(v)} for v in write["values"]]}
                ],
            }
        )


def combined(plans: Any) -> Any:
    return {
        key: [item for plan in plans for item in plan[key]]
        for key in ("requests", "writes", "additions")
    }


def encoded_size(plan: Any) -> Any:
    return len(
        json.dumps(
            {"requests": plan["requests"], "includeSpreadsheetInResponse": False},
            ensure_ascii=False,
        ).encode("utf-8")
    )


def finish_batch(bid: Any, ids: Any, outcome: Any) -> Any:
    with store.connection(write=True) as con:
        con.execute("UPDATE write_batches SET outcome=? WHERE id=?", (outcome, bid))
        if outcome in ("applied", "applied_format_changed"):
            con.executemany(
                "UPDATE proposals SET state='applied' WHERE id=?", [(pid,) for pid in ids]
            )
            # Other resumed runs may have cached the same missing dates too.
            # Proposal conflict baselines remain in proposal_context, independently.
            con.execute("DELETE FROM run_documents WHERE document_id=?", (config.SPREADSHEET_ID,))
    store.audit("batch_write_result", batch_id=bid, proposal_ids=ids, outcome=outcome)


def verify_presentation(client: Any, before: Any, plan: Any, after: Any = None) -> bool:
    originals = {s["properties"]["sheetId"]: sheets.cell_map(s) for s in before["sheets"]}
    capacities = {
        s["properties"]["sheetId"]: s["properties"]["gridProperties"]["rowCount"]
        for s in before["sheets"]
    }
    writes = [
        w
        for w in plan["writes"]
        if w["sheet_id"] in originals and w["row"] < capacities[w["sheet_id"]]
    ]
    if not writes:
        return True
    after = (
        after
        if after is not None
        else sheets.filtered(
            client,
            [
                {
                    "sheetId": w["sheet_id"],
                    "startRowIndex": w["row"],
                    "endRowIndex": w["row"] + 1,
                    "startColumnIndex": w["column"],
                    "endColumnIndex": w["column"] + len(w["values"]),
                }
                for w in writes
            ],
            sheets.STYLE_FIELDS,
        )
    )
    current = {s["properties"]["sheetId"]: sheets.cell_map(s) for s in after["sheets"]}
    properties = ("userEnteredFormat", "dataValidation", "note", "textFormatRuns", "chipRuns")
    for w in writes:
        for index in range(len(w["values"])):
            pos = (w["row"], w["column"] + index)
            old = originals[w["sheet_id"]].get(pos, {})
            new = current.get(w["sheet_id"], {}).get(pos, {})
            if {k: v for k, v in old.items() if k in properties} != {
                k: v for k, v in new.items() if k in properties
            }:
                return False
    return True


def matches_write(data: Any, plan: Any) -> bool:
    target = plan.get("status_target")
    if target:
        try:
            if locate(data, target)["row"] != target["row"]:
                return False
        except ValueError:
            return False
    return bool(sheets.matches_plan(data, plan))


def recover(client: Any) -> Any:
    with store.connection() as con:
        rows = con.execute(
            "SELECT * FROM write_batches WHERE document_id=? AND outcome IN ('sending','uncertain')",
            (config.SPREADSHEET_ID,),
        ).fetchall()
    for row in rows:
        data = sheets.working_data(client)
        plan = json.loads(row["plan"])
        if not matches_write(data, plan):
            raise UncertainWriteError(
                "An unresolved batch write needs reconciliation; no further writes were sent. Batch: "
                + row["id"]
            )
        preserved = verify_presentation(client, json.loads(row["before_state"]), plan)
        finish_batch(
            row["id"],
            json.loads(row["proposal_ids"]),
            "applied" if preserved else "applied_format_changed",
        )
        if not preserved:
            raise ValueError(
                "Values were recovered, but target presentation changed. Inspect batch " + row["id"]
            )


class ChunkSendFailure(Exception):
    """A request may have reached Sheets; callers must never treat it as unattempted."""

    def __init__(self, state: str = "uncertain") -> None:
        super().__init__("Write outcome needs reconciliation. Inspect the trace log.")
        self.state = state


def commit_chunk(client: Any, before: Any, ids: Any, plan: Any) -> Any:
    bid = uuid.uuid4().hex
    backup = config.STATE / "sheets-backups" / ("batch-" + bid + ".json")
    backup.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "document_id": config.SPREADSHEET_ID,
        "proposal_ids": ids,
        "before": before,
        "plan": plan,
        "trace_id": store.TRACE_ID.get(),
    }
    backup.write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")
    with store.connection(write=True) as con:
        con.execute(
            "INSERT INTO write_batches VALUES(?,?,?,?,?,?,?,?)",
            (
                bid,
                config.SPREADSHEET_ID,
                json.dumps(ids),
                json.dumps(before),
                json.dumps(plan),
                "sending",
                store.TRACE_ID.get(),
                store.now(),
            ),
        )
    store.audit(
        "batch_write_started",
        batch_id=bid,
        proposal_ids=ids,
        backup=str(backup),
        ranges=[{k: v for k, v in w.items() if k != "values"} for w in plan["writes"]],
    )
    # From this point, even a local journal failure cannot establish that no
    # request was sent. Preserve that fact independently of database availability.
    try:
        failed = False
        try:
            with metrics.measure("sheets_write"):
                metrics.add("sheets_write_requests")
                sheets.execute(
                    client.spreadsheets().batchUpdate(
                        spreadsheetId=config.SPREADSHEET_ID,
                        body={"requests": plan["requests"], "includeSpreadsheetInResponse": False},
                    )
                )
        except Exception:
            failed = True
            finish_batch(bid, ids, "uncertain")
        try:
            with metrics.measure("write_verification"):
                target = plan.get("status_target")
                after = (
                    status_data(target["row"], client) if target else sheets.working_data(client)
                )
            if not matches_write(after, plan):
                finish_batch(bid, ids, "uncertain")
                raise UncertainWriteError(
                    "Batch write is not confirmed; no automatic replay. Batch: " + bid
                )
        except Exception:
            finish_batch(bid, ids, "uncertain")
            raise
        try:
            preserved = verify_presentation(client, before, plan, after if target else None)
        except Exception:
            finish_batch(bid, ids, "uncertain")
            raise
        finish_batch(bid, ids, "applied" if preserved else "applied_format_changed")
        if not preserved:
            raise ChunkSendFailure("applied_format_changed")
        return after, failed
    except ChunkSendFailure:
        raise
    except Exception as exc:
        raise ChunkSendFailure() from exc


def apply_sheets(ids: Any) -> list[dict[str, Any]]:
    client = sheets.service()
    recover(client)
    with store.connection() as con:
        if con.execute(
            "SELECT 1 FROM document_proposals d JOIN proposals p ON p.id=d.proposal_id WHERE d.document_id=? AND p.state='pending' AND d.outcome IN ('sending','uncertain')",
            (config.SPREADSHEET_ID,),
        ).fetchone():
            raise UncertainWriteError(
                "Resolve the legacy uncertain write before applying a new group."
            )
    records = load_proposals(ids)
    fresh_catalog = CATALOG.get() is None
    try:
        entries, _ = workbook.refresh()
    except ValueError as exc:
        return [{"proposal_id": pid, "state": "conflict", "error": str(exc)} for pid in ids]
    catalog = {j["id"]: j for j in entries}
    results, eligible, seen = [], [], set()
    for pid, row in zip(ids, records):
        if row:
            if row["job_id"] in seen:
                raise ValueError("Only one proposal per job is allowed in a group.")
            seen.add(row["job_id"])
        if not row:
            results.append({"proposal_id": pid, "state": "error", "error": "Unknown proposal."})
        elif row["state"] == "applied":
            results.append({"proposal_id": pid, "state": "applied", "replayed": False})
        elif row["state"] != "pending":
            results.append(
                {"proposal_id": pid, "state": "error", "error": "Proposal is not pending."}
            )
        else:
            eligible.append(row)
    # Legacy proposals retain their full-document check and are not silently converted.
    legacy = [r for r in eligible if r["version"] != 2]
    for row in legacy:
        try:
            sheets._apply_locked(row["id"])
            results.append({"proposal_id": row["id"], "state": "applied"})
        except Exception as exc:
            with store.connection() as con:
                unresolved = con.execute(
                    "SELECT 1 FROM document_proposals WHERE proposal_id=? AND outcome IN ('sending','uncertain')",
                    (row["id"],),
                ).fetchone()
            unexpected = not isinstance(exc, (ValueError, OSError))
            if unexpected:
                logging.getLogger(__name__).exception(
                    "Legacy write failed; trace_id=%s", store.TRACE_ID.get()
                )
            state = "uncertain" if unresolved else "error" if unexpected else "conflict"
            results.append(
                {
                    "proposal_id": row["id"],
                    "state": state,
                    "error": "Internal error. Inspect the trace log." if unexpected else str(exc),
                    **({"error_code": "internal_error"} if unexpected else {}),
                }
            )
            if unresolved or unexpected:
                reported = {result["proposal_id"] for result in results}
                return results + [
                    {"proposal_id": r["id"], "state": "not_attempted"}
                    for r in eligible
                    if r["id"] not in reported
                ]
    pending = [r for r in eligible if r["version"] == 2]
    while pending:
        try:
            target = None
            current = None
            if fresh_catalog and len(ids) == 1 and len(pending) == 1:
                row = pending[0]
                catalog_job = catalog.get(row["job_id"])
                prior = json.loads(row["relevant"])
                if (
                    catalog_job
                    and status_only(json.loads(row["body"]))
                    and prior.get("status_row") == catalog_job["row"]
                ):
                    try:
                        narrow = status_data(catalog_job["row"], client)
                        locate(narrow, catalog_job)
                    except ValueError:
                        pass
                    else:
                        current = narrow
                        target = catalog_job
            if current is None:
                current = sheets.working_data(client)
            valid = []
            with workbook.catalog_scope(entries):
                for row in pending[:50]:
                    try:
                        payload = json.loads(row["body"])
                        job = locate(current, catalog[row["job_id"]])
                        if relevant(current, job, payload) != saved_baseline(row):
                            raise ConflictError(
                                "Relevant job/application values changed; create a new proposal."
                            )
                        proposals.validate(row["job_id"], payload)
                        valid.append((row, job, payload))
                    except (ValueError, KeyError) as exc:
                        results.append(
                            {"proposal_id": row["id"], "state": "conflict", "error": str(exc)}
                        )
            pending = pending[50:]
            if not valid:
                continue
            if target is None:
                sheets.target_presentation(current, [(j, p) for _, j, p in valid], client)
            working = copy.deepcopy(current)
            plans: list[dict[str, Any]] = []
            selected: list[str] = []
            for index, (row, job, payload) in enumerate(valid):
                try:
                    if relevant(current, job, payload) != saved_baseline(row):
                        raise ConflictError("Relevant values changed while reading target cells.")
                    with metrics.measure("prepare"):
                        plan = (
                            sheets.prepare(working, job, payload, status_cell_only=True)
                            if target is not None
                            else sheets.prepare(working, job, payload)
                        )
                    if encoded_size(combined(plans + [plan])) > MAX_BYTES:
                        if not plans:
                            results.append(
                                {
                                    "proposal_id": row["id"],
                                    "state": "error",
                                    "error": "Single proposal exceeds 1 MiB.",
                                }
                            )
                            continue
                        pending = [r for r, _, _ in valid[index:]] + pending
                        break
                    plans.append(plan)
                    selected.append(row["id"])
                    advance(working, plan)
                except ValueError as exc:
                    results.append(
                        {"proposal_id": row["id"], "state": "conflict", "error": str(exc)}
                    )
            if not selected:
                continue
            try:
                write_plan = combined(plans)
                if target is not None:
                    write_plan["status_target"] = target
                _, recovered = commit_chunk(client, current, selected, write_plan)
                results.extend(
                    {"proposal_id": pid, "state": "applied", "recovered_after_error": recovered}
                    for pid in selected
                )
            except ChunkSendFailure as exc:
                logging.getLogger(__name__).exception(
                    "Batch write or verification failed; trace_id=%s", store.TRACE_ID.get()
                )
                results.extend(
                    {
                        "proposal_id": pid,
                        "state": exc.state,
                        "error": "Write outcome needs reconciliation. Inspect the trace log.",
                    }
                    for pid in selected
                )
                results.extend({"proposal_id": r["id"], "state": "not_attempted"} for r in pending)
                break
        except Exception:
            logging.getLogger(__name__).exception(
                "Batch preparation failed; trace_id=%s", store.TRACE_ID.get()
            )
            reported = {result["proposal_id"] for result in results}
            results.extend(
                {"proposal_id": row["id"], "state": "not_attempted"}
                for row in eligible
                if row["id"] not in reported
            )
            break
    return results
