"""Group-scale contracts, conflict isolation, and uncertain-write recovery."""

import json
import unittest
from unittest.mock import patch

import test_sheets
from helpers.sheets import SheetsFixture

from jobmailgate import batch, mail_cache, proposals, runs, sheets, store, workbook
from jobmailgate.adapters import sheets_writer as sheet_writer

cell = test_sheets.cell


class BatchWrites(SheetsFixture, unittest.TestCase):
    def test_unexpected_legacy_failure_is_not_a_conflict(self):
        jobs = self.add_jobs(2)
        ids = [proposals.create(j["id"], {"job_status": "4 Odbili me", "cases": []}) for j in jobs]
        with patch.object(
            sheets, "_apply_locked", side_effect=RuntimeError("private implementation detail")
        ):
            result = batch.apply_changes(ids)["results"]
        self.assertEqual([r["state"] for r in result], ["error", "not_attempted"])
        self.assertEqual(result[0]["error_code"], "internal_error")
        self.assertNotIn("private implementation detail", str(result))

    def test_uncertain_legacy_reports_every_remaining_proposal_in_order(self):
        jobs = self.add_jobs(3)
        ids = [
            proposals.create(j["id"], {"job_status": "4 Odbili me", "cases": []}) for j in jobs[:2]
        ]
        ids.append(batch.create(jobs[2]["id"], {"job_status": "4 Odbili me", "cases": []}))

        def timeout(pid):
            with store.connection(write=True) as con:
                con.execute(
                    "UPDATE document_proposals SET outcome='uncertain' WHERE proposal_id=?", (pid,)
                )
            raise TimeoutError("simulated timeout")

        with patch.object(sheets, "_apply_locked", side_effect=timeout) as write:
            result = batch.apply_changes(ids)["results"]
        self.assertEqual([r["proposal_id"] for r in result], ids)
        self.assertEqual(
            [r["state"] for r in result], ["uncertain", "not_attempted", "not_attempted"]
        )
        self.assertEqual(write.call_count, 1)

    def test_results_preserve_input_order_when_missing_and_valid_are_mixed(self):
        pid = batch.create(self.job["id"], self.payload)
        result = batch.apply_changes([pid, "missing"])["results"]
        self.assertEqual([r["proposal_id"] for r in result], [pid, "missing"])
        self.assertEqual([r["state"] for r in result], ["applied", "error"])

    def test_applied_write_invalidates_run_history_baseline(self):
        jid = self.job["id"]
        with store.connection(write=True) as con:
            con.execute(
                "INSERT INTO operation_runs(id,catalog,mode,created_at,source_id,account) VALUES(?,?,?,?,?,?)",
                (
                    "facts-run",
                    json.dumps([self.job]),
                    "cached",
                    store.now(),
                    runs.source_identity(),
                    mail_cache.account_key(),
                ),
            )
            con.execute("INSERT INTO run_jobs(run_id,job_id) VALUES(?,?)", ("facts-run", jid))
        before = runs.history("facts-run", jid)
        pid = batch.create(jid, self.payload, "facts-run")
        self.assertEqual(batch.apply_changes([pid])["results"][0]["state"], "applied")
        after = runs.history("facts-run", jid)
        self.assertNotEqual(before, after)
        self.assertEqual(len(after), 3)

    def add_jobs(self, count):
        rows = self.api.data["sheets"][0]["data"][0]["rowData"]
        for n in range(1, count):
            rows.append(
                {
                    "values": [
                        cell("Company " + str(n)),
                        cell("Engineer"),
                        cell("https://example.test/" + str(n + 1)),
                        cell("3 Cekam"),
                    ]
                }
            )
        self.api.data["sheets"][0]["properties"]["gridProperties"]["rowCount"] = max(count + 1, 100)
        return workbook.refresh()[0]

    def test_55_proposals_use_two_writes_and_repeat_is_idempotent(self):
        jobs = self.add_jobs(55)
        with store.connection(write=True) as con:
            for index, job in enumerate(jobs):
                con.execute(
                    "INSERT INTO cases VALUES(?,?,?,?)",
                    ("bulk-" + str(index), job["id"], "Bulk", store.now()),
                )
        ids = [
            batch.create(
                j["id"],
                {
                    "job_status": "4 Odbili me",
                    "cases": [
                        {
                            "id": "bulk-" + str(index),
                            "status": "4 Odbili me",
                            "sources": [],
                            "stages": [],
                        }
                    ],
                },
            )
            for index, j in enumerate(jobs)
        ]
        before = sheets.formatting(self.api.data)[7]
        result = batch.apply_changes(ids)
        self.assertEqual([r["state"] for r in result["results"]], ["applied"] * 55)
        self.assertEqual(len(self.api.batches), 2)
        self.assertEqual(result["metrics"]["sheets_write_requests"], 2)
        self.assertEqual(sheets.formatting(self.api.data)[7], before)
        batch.apply_changes(ids)
        self.assertEqual(len(self.api.batches), 2)
        self.assertEqual({r["status"] for r in workbook.refresh()[0]}, {"4 Odbili me"})
        managed = next(s for s in self.api.data["sheets"] if s["properties"]["title"] == "Prijave")
        self.assertEqual(len(sheets.sheet_rows(managed, 8)), 56)
        self.assertEqual(managed["properties"]["gridProperties"]["rowCount"], 56)

    def test_later_chunk_read_failure_preserves_completed_results(self):
        jobs = self.add_jobs(55)
        ids = [batch.create(j["id"], {"job_status": "1 U toku", "cases": []}) for j in jobs]
        original = sheets.working_data
        calls = 0

        def fail_after_first_chunk(*args, **kwargs):
            nonlocal calls
            calls += 1
            if len(self.api.batches) == 1 and calls > 2:
                raise RuntimeError("private upstream detail")
            return original(*args, **kwargs)

        with patch.object(sheets, "working_data", side_effect=fail_after_first_chunk):
            result = batch.apply_changes(ids)
        self.assertEqual(
            [r["state"] for r in result["results"]], ["applied"] * 50 + ["not_attempted"] * 5
        )
        self.assertEqual(len(self.api.batches), 1)

    def test_unrelated_edit_and_row_move_do_not_conflict(self):
        jobs = self.add_jobs(2)
        pid = batch.create(jobs[0]["id"], {"job_status": "1 U toku", "cases": []})
        rows = self.api.data["sheets"][0]["data"][0]["rowData"]
        rows[2]["values"][3] = cell("external change")
        rows[1], rows[2] = rows[2], rows[1]
        result = batch.apply_changes([pid])
        self.assertEqual(result["results"][0]["state"], "applied")
        self.assertEqual(rows[1]["values"][3]["userEnteredValue"]["stringValue"], "external change")
        self.assertEqual(sheets.rows(self.api.data)[1]["status"], "1 U toku")

    def test_conflicting_job_is_skipped_other_job_applies(self):
        jobs = self.add_jobs(2)
        ids = [batch.create(j["id"], {"job_status": "1 U toku", "cases": []}) for j in jobs]
        self.api.data["sheets"][0]["data"][0]["rowData"][1]["values"][3] = cell("manually changed")
        result = batch.apply_changes(ids)
        self.assertEqual(
            {r["proposal_id"]: r["state"] for r in result["results"]},
            {ids[0]: "conflict", ids[1]: "applied"},
        )
        self.assertEqual(len(self.api.batches), 1)

    def test_multiple_cases_stages_and_formula_text_preserved(self):
        pid = batch.create(self.job["id"], self.payload)
        result = batch.apply_changes([pid])
        self.assertEqual(result["results"][0]["state"], "applied")
        history = workbook.application_history(self.job["id"])
        self.assertEqual(len(history), 3)
        stage = next(r for r in history if r["sheet"] == "Faza 1")
        self.assertTrue(stage["values"]["Opis"].startswith("=HYPERLINK"))
        count = len(self.api.batches)
        result = batch.apply_changes([batch.create(self.job["id"], self.payload)])
        self.assertEqual(result["results"][0]["state"], "applied")
        self.assertEqual(len(workbook.application_history(self.job["id"])), 3)
        self.assertEqual(len(self.api.batches), count + 1)

    def test_database_failure_after_send_is_uncertain_and_recovers(self):
        pid = batch.create(self.job["id"], self.payload)
        with patch.object(sheet_writer, "finish_batch", side_effect=OSError("private db detail")):
            result = batch.apply_changes([pid])
        self.assertEqual(result["results"][0]["state"], "uncertain")
        self.assertNotIn("private db detail", str(result))
        self.assertEqual(len(self.api.batches), 1)
        with store.connection() as con:
            self.assertEqual(
                con.execute("SELECT outcome FROM write_batches").fetchone()[0], "sending"
            )
        recovered = batch.apply_changes([pid])
        self.assertEqual(recovered["results"][0]["state"], "applied")
        self.assertEqual(len(self.api.batches), 1)

    def test_unexpected_verification_error_is_sanitized(self):
        pid = batch.create(self.job["id"], self.payload)
        with patch.object(
            sheet_writer, "verify_presentation", side_effect=RuntimeError("private detail")
        ):
            result = batch.apply_changes([pid])
        self.assertEqual(result["results"][0]["state"], "uncertain")
        self.assertNotIn("private detail", str(result))
        self.assertEqual(len(self.api.batches), 1)

    def test_timeout_after_commit_recovers_without_second_write(self):
        pid = batch.create(self.job["id"], self.payload)
        self.api.failure = "after"
        result = batch.apply_changes([pid])
        self.assertEqual(result["results"][0]["state"], "applied")
        self.assertTrue(result["results"][0]["recovered_after_error"])
        batch.apply_changes([pid])
        self.assertEqual(len(self.api.batches), 1)

    def test_timeout_before_write_is_uncertain_and_never_replayed(self):
        pid = batch.create(self.job["id"], self.payload)
        self.api.failure = "before"
        result = batch.apply_changes([pid])
        self.assertEqual(result["results"][0]["state"], "uncertain")
        self.api.failure = None
        with self.assertRaisesRegex(ValueError, "unresolved"):
            batch.apply_changes([pid])
        self.assertEqual(len(self.api.batches), 1)

    def test_formula_added_to_target_is_not_overwritten(self):
        pid = batch.create(self.job["id"], self.payload)
        self.api.data["sheets"][0]["data"][0]["rowData"][1]["values"][3] = {
            "userEnteredValue": {"formulaValue": '="3 Cekam"'},
            "effectiveValue": {"stringValue": "3 Cekam"},
        }
        result = batch.apply_changes([pid])
        self.assertEqual(result["results"][0]["state"], "conflict")
        self.assertFalse(self.api.batches)

    def test_duplicate_jobs_and_oversized_proposals(self):
        ids = [batch.create(self.job["id"], self.payload) for _ in range(2)]
        with self.assertRaisesRegex(ValueError, "one proposal"):
            batch.apply_changes(ids)
        with patch.object(sheet_writer, "MAX_BYTES", 1):
            result = batch.apply_changes(ids[:1])
        self.assertEqual(result["results"][0]["state"], "error")
        self.assertFalse(self.api.batches)

    def test_legacy_keeps_original_global_fingerprint(self):
        pid = proposals.create(self.job["id"], self.payload)
        self.api.data["properties"]["locale"] = "en_US"
        result = batch.apply_changes([pid])
        self.assertEqual(result["results"][0]["state"], "conflict")
        self.assertFalse(self.api.batches)

    def test_new_records_allocate_distinct_rows_in_shared_sheets(self):
        jobs = self.add_jobs(2)
        with store.connection(write=True) as con:
            con.execute(
                "INSERT INTO cases VALUES(?,?,?,?)", ("other", jobs[1]["id"], "Other", store.now())
            )
        first = batch.create(jobs[0]["id"], self.payload)
        second = batch.create(
            jobs[1]["id"],
            {
                "cases": [
                    {
                        "id": "other",
                        "sources": [],
                        "stages": [{"number": 1, "description": "Other stage", "sources": []}],
                    }
                ]
            },
        )
        result = batch.apply_changes([first, second])
        self.assertEqual([r["state"] for r in result["results"]], ["applied", "applied"])
        self.assertEqual(len(self.api.batches), 1)
        self.assertEqual(len(workbook.application_history(jobs[0]["id"])), 3)
        self.assertEqual(len(workbook.application_history(jobs[1]["id"])), 2)

    def test_run_shares_history_and_proposal_snapshot(self):
        jobs = self.add_jobs(3)
        run = "saved-run"
        with store.connection(write=True) as con:
            con.execute(
                "INSERT INTO operation_runs(id,catalog,mode,created_at,source_id,account) VALUES(?,?,?,?,?,?)",
                (
                    run,
                    json.dumps(jobs),
                    "updates",
                    store.now(),
                    runs.source_identity(),
                    mail_cache.account_key(),
                ),
            )
            con.executemany(
                "INSERT INTO run_jobs(run_id,job_id) VALUES(?,?)", [(run, j["id"]) for j in jobs]
            )
        self.api.reads.clear()
        for job in jobs:
            self.assertEqual(runs.history(run, job["id"]), [])
            batch.create(job["id"], {"job_status": "1 U toku", "cases": []}, run)
        self.assertEqual(len(self.api.reads), 2)
        self.assertTrue(all(r.get("fields") != sheets.FIELDS for r in self.api.reads))

    def test_recovery_after_process_exit_does_not_write_again(self):
        pid = batch.create(self.job["id"], self.payload)
        original = sheet_writer.finish_batch

        def interrupted(bid, ids, outcome):
            if outcome == "applied":
                raise SystemExit("simulated process exit after API commit")
            return original(bid, ids, outcome)

        with patch.object(sheet_writer, "finish_batch", side_effect=interrupted):
            with self.assertRaises(SystemExit):
                batch.apply_changes([pid])
        result = batch.apply_changes([pid])
        self.assertEqual(result["results"][0]["state"], "applied")
        self.assertEqual(len(self.api.batches), 1)

    def test_missing_fixed_sheet_is_rejected_before_grid_read(self):
        self.api.data["sheets"][0]["properties"]["sheetId"] = 99
        self.api.reads.clear()
        with self.assertRaisesRegex(ValueError, "removed"):
            sheets.working_data(self.api)
        self.assertEqual(len(self.api.reads), 1)
