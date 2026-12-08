import unittest

from helpers.gmail import AgentFixture

from jobmailgate import store
from jobmailgate.adapters.analysis_plan_repository import PlanRequest, atomic_write, previous, save
from jobmailgate.domain.analysis_plans import AnalysisItem, case_identifier, merge_changes
from jobmailgate.domain.errors import ConflictError
from jobmailgate.domain.models import Proposal


class AnalysisPlanTests(AgentFixture, unittest.TestCase):
    def item(self, note=""):
        return AnalysisItem(
            request_id="retry",
            job_id=self.jobs[0]["id"],
            message_ids=["m1"],
            facts={"irrelevant": [{"message_id": "m1", "reason": "Unrelated"}]},
            note=note,
        )

    def test_identical_retry_reuses_plan_and_changed_payload_conflicts(self):
        item = self.item()
        request = PlanRequest.from_item("run", item)
        with atomic_write():
            saved = save(
                request,
                item.message_ids,
                item.facts.model_dump(),
                item.note,
                {"new-case": case_identifier(request.analysis_id, "new-case")},
                None,
                "completed",
            )
        self.assertEqual(previous(PlanRequest.from_item("run", self.item())), saved)
        with self.assertRaises(ConflictError):
            previous(PlanRequest.from_item("run", self.item("changed")))

    def test_atomic_failure_rolls_back_all_local_changes(self):
        item = self.item()
        request = PlanRequest.from_item("run", item)
        with self.assertRaisesRegex(ValueError, "stop"), atomic_write():
            store.audit("synthetic_test")
            save(request, item.message_ids, {}, "", {}, None, "completed")
            with store.connection(write=True) as con:
                con.execute("INSERT INTO cases VALUES('changed','job','label','at')")
            raise ValueError("stop")
        self.assertIsNone(previous(request))
        with store.connection() as con:
            self.assertIsNone(con.execute("SELECT id FROM cases WHERE id='changed'").fetchone())

    def test_merge_keeps_unmentioned_values_and_phases(self):
        change = Proposal(cases=[{"id": "case", "stages": [{"number": 1, "note": "New note"}]}])
        history = [
            {
                "sheet": "Prijave",
                "values": {
                    "ID prijave": "case",
                    "Datum prijave": "2025-01-01",
                    "Status": "Submitted",
                    "Izvori": "m1",
                },
            },
            {
                "sheet": "Faza 1",
                "values": {"ID prijave": "case", "Opis": "Screening", "Izvori": "m1"},
            },
            {"sheet": "Faza 2", "values": {"ID prijave": "case", "Opis": "Interview"}},
        ]
        case = merge_changes(change, history)["cases"][0]
        self.assertEqual(case["applied_date"], "2025-01-01")
        self.assertEqual(case["status"], "Submitted")
        self.assertEqual(case["stages"][0]["description"], "Screening")
        self.assertEqual(case["stages"][0]["note"], "New note")
        self.assertEqual(case["stages"][1]["description"], "Interview")
