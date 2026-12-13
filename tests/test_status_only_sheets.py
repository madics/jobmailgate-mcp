import unittest
from copy import deepcopy
from unittest.mock import patch

from helpers.sheets import SheetsFixture, cell

from jobmailgate import sheets
from jobmailgate.application import writes


class TargetedSheetsStatus(SheetsFixture, unittest.TestCase):
    def prepare_status(self):
        return writes.create(self.job["id"], {"cases": [], "job_status": "1 U toku"})

    def test_targeted_update_preserves_presentation_and_skips_the_wide_snapshot(self):
        status = self.api.data["sheets"][0]["data"][0]["rowData"][1]["values"][3]
        expected_style = deepcopy(status["userEnteredFormat"])
        expected_validation = deepcopy(status["dataValidation"])
        with patch.object(sheets, "working_data", side_effect=AssertionError("wide snapshot")):
            pid = self.prepare_status()
            result = writes.apply_changes([pid])["results"][0]
        self.assertEqual(result["state"], "applied", result)
        current = self.api.data["sheets"][0]["data"][0]["rowData"][1]["values"][3]
        self.assertEqual(current["userEnteredValue"], {"stringValue": "1 U toku"})
        self.assertEqual(current["userEnteredFormat"], expected_style)
        self.assertEqual(current["dataValidation"], expected_validation)
        self.assertEqual(len(self.api.batches), 1)

    def test_moved_row_uses_the_wider_identity_check(self):
        pid = self.prepare_status()
        rows = self.api.data["sheets"][0]["data"][0]["rowData"]
        rows.insert(
            1,
            {
                "values": [
                    cell("Other"),
                    cell("Title"),
                    cell("https://example.test/new"),
                    cell("Open"),
                ]
            },
        )
        with patch.object(sheets, "working_data", wraps=sheets.working_data) as wide:
            applied = writes.apply_changes([pid])["results"][0]
        self.assertEqual(applied["state"], "applied", applied)
        self.assertGreater(wide.call_count, 0)
        current = self.api.data["sheets"][0]["data"][0]["rowData"]
        self.assertEqual(current[1]["values"][3], cell("Open"))
        self.assertEqual(current[2]["values"][3]["userEnteredValue"], {"stringValue": "1 U toku"})

    def test_duplicate_identity_and_changed_status_are_conflicts(self):
        pid = self.prepare_status()
        rows = self.api.data["sheets"][0]["data"][0]["rowData"]
        rows.append(deepcopy(rows[1]))
        self.assertEqual(writes.apply_changes([pid])["results"][0]["state"], "conflict")
        rows.pop()
        rows[1]["values"][3]["userEnteredValue"] = {"stringValue": "Manual change"}
        self.assertEqual(writes.apply_changes([pid])["results"][0]["state"], "conflict")
        self.assertEqual(self.api.batches, [])

    def test_identity_changed_after_sending_remains_uncertain(self):
        pid = self.prepare_status()
        apply = self.api.apply

        def during_write(requests):
            outcome = apply(requests)
            self.api.data["sheets"][0]["data"][0]["rowData"][1]["values"][0] = cell("Moved")
            return outcome

        with patch.object(self.api, "apply", side_effect=during_write):
            result = writes.apply_changes([pid])["results"][0]
        self.assertEqual(result["state"], "uncertain")
        with self.assertRaisesRegex(ValueError, "unresolved batch"):
            writes.apply_changes([pid])
        self.assertEqual(len(self.api.batches), 1)
