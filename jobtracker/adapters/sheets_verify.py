"""Opt-in live integration check. Writes only to an application-created copy."""

import json
import uuid
from datetime import date
from typing import Any

from jobtracker import batch, config, sheets, sheets_auth, store, workbook
from jobtracker.domain.records import ProposalInput


def run() -> None:
    source_id = config.SPREADSHEET_ID
    before_source = sheets.snapshot()
    drive = sheets_auth.api("drive", "v3")
    copied = sheets.execute(
        drive.files().copy(
            fileId=source_id,
            body={"name": "Job Application Tracker MCP verification " + store.now()},
            fields="id",
            supportsAllDrives=True,
        )
    )
    copy_id = copied["id"]
    if copy_id == source_id:
        raise ValueError("Copy returned the source identity. Verification refused.")
    print("Verification copy: https://docs.google.com/spreadsheets/d/" + copy_id + "/edit")
    report_dir = config.LOG / "sheets-verification" / copy_id
    report_dir.mkdir(parents=True, exist_ok=True)
    report = {"source_document": source_id, "test_document": copy_id, "passed": False}
    try:
        from jobtracker.runtime import create_application
        from jobtracker.runtime import current as current_application

        settings = current_application().settings.model_copy(
            update={"spreadsheet_id": copy_id, "state": report_dir / "state"}
        )
        with create_application(settings).scope():
            initial = sheets.fetch()
            sheets.save_binding(sheets.discover_binding(initial))
            entries, _ = workbook.refresh()
            if not entries:
                raise ValueError("No job rows available for the copy verification.")
            job = entries[0]
            cells = sheets.cell_map(sheets.main_sheet(initial))
            current = cells.get((job["row"] - 1, 3), {})
            validation = current.get("dataValidation", {}).get("condition", {})
            if not validation:
                for table in sheets.main_sheet(initial).get("tables", []):
                    for column in table.get("columnProperties", []):
                        if column.get("columnIndex", 0) == 3:
                            validation = column.get("dataValidationRule", {}).get("condition", {})
            choices = [v.get("userEnteredValue", "") for v in validation.get("values", [])]
            if validation.get("type") == "ONE_OF_LIST":
                status = next((v for v in choices if v and v != job["status"]), job["status"])
            elif validation:
                status = job["status"]  # do not invent an invalid status for a custom rule
            else:
                status = "MCP verification"
            titles = {s["properties"]["title"] for s in initial["sheets"]}
            stage = next((n for n in range(1, 101) if f"Faza {n}" not in titles), None)
            if stage is None:
                raise ValueError(
                    "All 100 stage sheets exist; choose a separate smaller verification document."
                )
            cid = "verification-" + uuid.uuid4().hex
            with store.connection(write=True) as con:
                con.execute(
                    "INSERT INTO cases VALUES(?,?,?,?)",
                    (cid, job["id"], "Verification only", store.now()),
                )
            payload: ProposalInput = {
                "job_status": status,
                "cases": [
                    {
                        "id": cid,
                        "status": status,
                        "sources": [],
                        "applied_date": date.today().isoformat(),
                        "stages": [
                            {
                                "number": stage,
                                "assigned_date": date.today().isoformat(),
                                "description": "=MCP verification literal",
                                "sources": [],
                            }
                        ],
                    }
                ],
            }
            pid = batch.create(job["id"], payload)

            def apply_checked(proposal_id: str) -> Any:
                result = batch.apply_changes([proposal_id])
                if any(r["state"] != "applied" for r in result["results"]):
                    raise ValueError("Copy batch failed: " + json.dumps(result["results"]))
                return result

            first_result = apply_checked(pid)
            apply_checked(pid)  # repeated application must not create another row
            after = sheets.snapshot()
            history = workbook.application_history(job["id"])
            ours = [r for r in history if r["values"]["ID prijave"] == cid]
            if len(ours) != 2 or not any(
                r["values"].get("Opis") == "=MCP verification literal" for r in ours
            ):
                raise ValueError("Application/stage or literal-text verification failed.")
            expected_format = sheets.formatting(initial)
            actual_format = sheets.formatting(after)
            if any(actual_format.get(sid) != fmt for sid, fmt in expected_format.items()):
                raise ValueError("Existing sheet presentation differs after the copy test.")
            # Verify unchanged values/formulas outside the explicit status target and appended history.
            before_cells = sheets.cell_map(sheets.main_sheet(initial))
            after_cells = sheets.cell_map(sheets.main_sheet(after))
            target = (job["row"] - 1, 3)
            if any(
                after_cells.get(pos, {}).get("userEnteredValue") != c.get("userEnteredValue")
                for pos, c in before_cells.items()
                if pos != target
            ):
                raise ValueError("Unrelated job-sheet values or formulas changed.")
            payload["cases"][0]["stages"] = []
            payload.pop("job_status")
            apply_checked(batch.create(job["id"], payload))
            ours = [
                r
                for r in workbook.application_history(job["id"])
                if r["values"]["ID prijave"] == cid
            ]
            if len(ours) != 1:
                raise ValueError("Stage removal/update-by-ID verification failed.")
            report.update(
                passed=True,
                existing_formatting_preserved=True,
                unrelated_values_preserved=True,
                repeated_confirmation_verified=True,
                stage_add_and_clear_verified=True,
                group_write_verified=True,
                first_write_metrics=first_result["metrics"],
            )
    finally:
        try:
            report["source_unchanged"] = sheets.digest(sheets.snapshot()) == sheets.digest(
                before_source
            )
        except Exception:
            report["source_unchanged"] = None
        (report_dir / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    if report["source_unchanged"] is not True:
        raise ValueError(
            "Source changed concurrently or could not be rechecked. Inspect the source and report."
        )
    print("Live copy checks passed. Source unchanged. Copy retained for visual review.")
    print("Report: " + str(report_dir / "report.json"))
