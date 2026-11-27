"""Provider-specific writes and recovery; no transport handlers."""

import hashlib
import json
import os
import shutil
import uuid
from typing import Any

from filelock import FileLock
from openpyxl import load_workbook
from openpyxl.cell.rich_text import CellRichText

from jobmailgate import config, proposals, store, workbook
from jobmailgate.application.writes import load_proposals
from jobmailgate.domain.records import managed_name


def excel_relevant(job: Any, payload: Any, wb: Any = None) -> dict[str, Any]:
    own = wb is None
    wb = wb or load_workbook(config.WORKBOOK, rich_text=True)
    try:
        main = wb.worksheets[0]
        matches = [
            r
            for r in main.iter_rows(min_row=2)
            if all(
                workbook.norm(str(r[i].value or "")) == workbook.norm(job[k])
                for i, k in enumerate(("company", "title", "url"))
            )
        ]
        if len(matches) != 1:
            raise ValueError("Job identity is missing or duplicated.")
        row = matches[0]
        result: dict[str, Any] = {
            "identity": [str(c.value or "") for c in row[:3]],
            "header": [c.value for c in main[1][:4]],
            "records": {},
        }
        if payload.get("job_status"):
            result["status"] = row[3].value
        ids = {c["id"] for c in payload["cases"]}
        for ws in wb.worksheets:
            if managed_name(ws.title):
                selected = [
                    list(r[:8]) for r in ws.iter_rows(min_row=2, values_only=True) if r[0] in ids
                ]
                if selected:
                    result["records"][ws.title] = sorted(selected, key=lambda r: str(r[0]))
        return result
    finally:
        if own:
            wb.close()


def apply_excel(ids: Any) -> list[dict[str, Any]]:
    config.STATE.mkdir(parents=True, exist_ok=True)
    with FileLock(str(config.STATE / "excel-write.lock"), timeout=30):
        recover_excel()
        records = load_proposals(ids)
        pending = [r for r in records if r and r["state"] == "pending"]
        if len({r["job_id"] for r in pending}) != len(pending):
            raise ValueError("Only one proposal per job is allowed in a group.")
        results = []
        legacy = [r for r in pending if r["version"] != 2]
        for legacy_row in legacy:
            try:
                proposals.apply(legacy_row["id"])
                results.append({"proposal_id": legacy_row["id"], "state": "applied"})
            except (ValueError, OSError) as exc:
                results.append(
                    {"proposal_id": legacy_row["id"], "state": "conflict", "error": str(exc)}
                )
        entries, _ = workbook.refresh()
        fingerprint = workbook.fingerprint()
        wb = load_workbook(config.WORKBOOK, rich_text=True)
        applied = []
        temporary = config.WORKBOOK.with_name(
            config.WORKBOOK.stem + "." + uuid.uuid4().hex + ".tmp.xlsx"
        )
        try:
            with workbook.catalog_scope(entries):
                for pid, row in zip(ids, records):
                    if not row:
                        results.append(
                            {"proposal_id": pid, "state": "error", "error": "Unknown proposal."}
                        )
                        continue
                    if row in legacy:
                        continue
                    if row["state"] == "applied":
                        results.append({"proposal_id": pid, "state": "applied", "replayed": False})
                        continue
                    if row["state"] != "pending":
                        results.append(
                            {
                                "proposal_id": pid,
                                "state": "error",
                                "error": "Proposal is not pending.",
                            }
                        )
                        continue
                    try:
                        payload = json.loads(row["body"])
                        job = proposals.validate(row["job_id"], payload)
                        if excel_relevant(job, payload, wb) != json.loads(row["relevant"]):
                            raise ValueError("Relevant values changed; create a new proposal.")
                        existing_sheets = set(wb.sheetnames)
                        try:
                            apply_excel_payload(wb, job, payload)
                        except Exception:
                            # Payload validation checks all target cells before changing
                            # existing values. Discard only empty sheets created in preparation.
                            for name in set(wb.sheetnames) - existing_sheets:
                                del wb[name]
                            raise
                        applied.append(pid)
                    except (ValueError, KeyError) as exc:
                        results.append({"proposal_id": pid, "state": "conflict", "error": str(exc)})
            if applied:
                wb.save(temporary)
                if workbook.fingerprint() != fingerprint:
                    raise ValueError("Workbook changed during preparation; nothing was saved.")
                backup = config.WORKBOOK.with_name(
                    config.WORKBOOK.stem + "." + uuid.uuid4().hex + ".backup.xlsx"
                )
                shutil.copy2(config.WORKBOOK, backup)
                # Sidecar enables recovery if the process exits immediately after replacement.
                journal = config.STATE / ("excel-batch-" + uuid.uuid4().hex + ".json")
                journal.write_text(
                    json.dumps(
                        {
                            "proposal_ids": applied,
                            "workbook": str(config.WORKBOOK),
                            "backup": str(backup),
                            "before_hash": fingerprint,
                            "after_hash": hashlib.sha256(temporary.read_bytes()).hexdigest(),
                            "outcome": "sending",
                            "trace_id": store.TRACE_ID.get(),
                        }
                    )
                )
                os.replace(temporary, config.WORKBOOK)
                with store.connection(write=True) as con:
                    con.executemany(
                        "UPDATE proposals SET state='applied' WHERE id=?",
                        [(pid,) for pid in applied],
                    )
                content = json.loads(journal.read_text())
                content["outcome"] = "applied"
                journal.write_text(json.dumps(content))
                results.extend({"proposal_id": pid, "state": "applied"} for pid in applied)
                store.audit("excel_batch_applied", proposal_ids=applied, backup=str(backup))
        finally:
            wb.close()
            temporary.unlink(missing_ok=True)
        return results


def recover_excel() -> Any:
    """Recover a replacement completed before SQLite commit; never replay an uncertain file."""
    for path in sorted(config.STATE.glob("excel-batch-*.json")):
        journal = json.loads(path.read_text())
        if journal.get("outcome") != "sending" or journal.get("workbook") != str(config.WORKBOOK):
            continue
        actual = workbook.fingerprint()
        if actual == journal["after_hash"]:
            with store.connection(write=True) as con:
                con.executemany(
                    "UPDATE proposals SET state='applied' WHERE id=?",
                    [(pid,) for pid in journal["proposal_ids"]],
                )
            journal["outcome"] = "applied"
        elif actual == journal["before_hash"]:
            journal["outcome"] = "not_written"
        else:
            raise ValueError(
                "Uncertain Excel replacement; inspect the workbook and journal before continuing."
            )
        path.write_text(json.dumps(journal))


def apply_excel_payload(wb: Any, job: Any, payload: Any) -> Any:
    main = wb.worksheets[0]
    edits = []
    if payload.get("job_status"):
        edits.append((main, job["row"], 4, [payload["job_status"]]))
    desired: dict[str, dict[str, Any]] = {"Prijave": {}}
    ids = {c["id"] for c in payload["cases"]}
    for item in payload["cases"]:
        cid = item["id"]
        desired["Prijave"][cid] = [
            cid,
            job["id"],
            job["company"],
            job["title"],
            item.get("applied_date"),
            item.get("status"),
            ", ".join(item.get("sources", [])),
            item.get("note"),
        ]
        for s in item.get("stages", []):
            desired.setdefault("Faza " + str(s["number"]), {})[cid] = [
                cid,
                job["id"],
                job["company"],
                job["title"],
                s.get("assigned_date"),
                s.get("description"),
                ", ".join(s.get("sources", [])),
                s.get("note"),
            ]
    for ws in wb.worksheets:
        if managed_name(ws.title):
            desired.setdefault(ws.title, {})
    for name, rows in desired.items():
        ws = proposals.sheet_with_headers(
            wb, name, proposals.CASE_HEADERS if name == "Prijave" else proposals.STAGE_HEADERS
        )
        indexes = {}
        for index, record in enumerate(ws.iter_rows(min_row=2, values_only=True), 2):
            if record[0]:
                if record[0] in indexes:
                    raise ValueError("Duplicate application ID.")
                indexes[record[0]] = index
                if record[0] in ids and record[1] != job["id"]:
                    raise ValueError("Application belongs to another job.")
        next_row = ws.max_row + 1
        for cid in ids & indexes.keys():
            edits.append((ws, indexes[cid], 1, rows.get(cid, [""] * 8)))
        for cid, values in rows.items():
            if cid not in indexes:
                edits.append((ws, next_row, 1, values))
                next_row += 1
    for ws, r, c, values in edits:
        for i in range(len(values)):
            target = ws.cell(r, c + i)
            if (
                target.data_type == "f"
                or isinstance(target.value, CellRichText)
                or target.coordinate in ws.merged_cells
            ):
                raise ValueError("A target cell contains a formula, rich text, or merged range.")
    for ws, r, c, values in edits:
        for i, value in enumerate(values):
            ws.cell(r, c + i).value = proposals.safe(value)
