import unittest
from unittest.mock import patch

from helpers.gmail import FakeUsers
from helpers.sheets import SheetsFixture, cell

from jobmailgate import mail_cache, runs, sheets, workbook
from jobmailgate.application import administrative_changes, prepare_analysis, writes
from jobmailgate.domain.analysis_plans import AnalysisItem
from jobmailgate.domain.models import AdministrativeChange


class AdministrativeBatch(SheetsFixture, unittest.TestCase):
    def test_shared_snapshot_idempotency_and_authorization(self):
        rows = self.api.data["sheets"][0]["data"][0]["rowData"]
        for index in range(2, 5):
            rows.append(
                {
                    "values": [
                        cell(f"Company{index}"),
                        cell("Engineer"),
                        cell(f"https://example.test/{index}"),
                        cell("3 Cekam"),
                    ]
                }
            )
        jobs, _ = workbook.refresh()
        run_id = runs.search_jobs([job["id"] for job in jobs], mode="cached")["run_id"]
        items = [
            AdministrativeChange(
                job_id=job["id"],
                request_id=f"review-{i}",
                expected_status="3 Cekam",
                target_status="4 Odbili me",
                note="Administrative decision under the user's 29-day rule.",
            )
            for i, job in enumerate(jobs)
        ]
        with patch.object(sheets, "working_data", wraps=sheets.working_data) as snapshot:
            initial = administrative_changes.prepare_batch(run_id, items)["results"]
            snapshot.assert_called_once()
            proposal_ids = [result["proposal_id"] for result in initial]
            retry = administrative_changes.prepare_batch(run_id, items)["results"]
            self.assertEqual(proposal_ids, [result["proposal_id"] for result in retry])
            self.assertTrue(all(result["reused"] for result in retry))
            changed = items[0].model_copy(update={"target_status": "Other"})
            conflict = administrative_changes.prepare_batch(run_id, [changed])["results"][0]
            self.assertEqual(conflict["error"]["code"], "conflict")
            snapshot.assert_called_once()
        self.assertEqual(self.api.batches, [])
        with patch.object(mail_cache, "account_key", return_value="other"):
            denied = writes.apply_changes(proposal_ids)["results"]
        self.assertTrue(all(row["error_code"] == "authorization" for row in denied))
        result = writes.apply_changes(proposal_ids)["results"]
        self.assertTrue(all(row["state"] == "applied" for row in result), result)
        self.assertEqual(len(self.api.batches), 1)

    def test_administrative_and_evidence_proposals_share_one_apply(self):
        rows = self.api.data["sheets"][0]["data"][0]["rowData"]
        for index in range(2, 8):
            rows.append(
                {
                    "values": [
                        cell(f"Company{index}"),
                        cell("Engineer"),
                        cell(f"https://example.test/{index}"),
                        cell("3 Cekam"),
                    ],
                }
            )
        jobs, _ = workbook.refresh()
        with patch("jobmailgate.gmail.service", return_value=FakeUsers()):
            run_id = runs.search_jobs([job["id"] for job in jobs])["run_id"]
        decisions = [
            AdministrativeChange(
                job_id=job["id"],
                request_id=f"admin-{i}",
                expected_status="3 Cekam",
                target_status="4 Odbili me",
                note="Administrative decision under the user's 29-day rule.",
            )
            for i, job in enumerate(jobs[:4])
        ]
        evidence = [
            AnalysisItem.model_validate(
                {
                    "request_id": f"email-{i}",
                    "job_id": job["id"],
                    "message_ids": ["m1"],
                    "facts": {"irrelevant": [{"message_id": "m1", "reason": "Different role"}]},
                    "changes": {"job_status": "1 U toku"},
                }
            )
            for i, job in enumerate(jobs[4:])
        ]
        administrative = administrative_changes.prepare_batch(run_id, decisions)["results"]
        analyzed = prepare_analysis.prepare_batch(run_id, evidence)["results"]
        prepared = administrative + analyzed
        self.assertTrue(all(row["state"] == "prepared" for row in prepared), prepared)
        applied = writes.apply_changes([row["proposal_id"] for row in prepared])
        self.assertEqual(applied["metrics"]["sheets_write_requests"], 1)
        self.assertTrue(all(row["state"] == "applied" for row in applied["results"]), applied)
        self.assertTrue(all(row["analysis_state"] == "completed" for row in applied["results"][4:]))
