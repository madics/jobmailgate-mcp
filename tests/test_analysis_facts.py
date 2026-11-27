import json
import unittest
from unittest.mock import patch

from helpers.gmail import AgentFixture

from jobmailgate import agent_flow, batch, gmail, mail_cache, runs, store, workbook


class PersistedAnalysis(AgentFixture, unittest.TestCase):
    def prepare(self):
        jid = self.jobs[0]["id"]
        run = runs.search_jobs([jid])["run_id"]
        agent_flow.read_candidates(jid, ["m1"])
        cid = agent_flow.assign(jid, ["m1"], label="First")["case_id"]
        facts = {
            "cases": [
                {
                    "id": cid,
                    "applied_date": "2023-11-14",
                    "status": "3 Cekam",
                    "sources": ["m1"],
                    "stages": [],
                }
            ]
        }
        return jid, run, facts

    def test_unchanged_status_cannot_hide_missing_application_date(self):
        jid, run, facts = self.prepare()
        with self.assertRaisesRegex(ValueError, "facts_json"):
            runs.complete(run, jid, ["m1"], "no_change", "Status unchanged.")
        with self.assertRaisesRegex(ValueError, "saved row"):
            runs.complete(run, jid, ["m1"], "no_change", facts_json=json.dumps(facts))
        pid = batch.create(jid, facts, run)
        with self.assertRaisesRegex(ValueError, "Apply the proposal"):
            runs.complete(run, jid, ["m1"], "proposal_created", facts_json=json.dumps(facts))
        self.assertEqual(batch.apply_changes([pid])["results"][0]["state"], "applied")
        self.assertEqual(workbook.job(jid)["status"], "3 Cekam")
        self.assertEqual(
            runs.complete(run, jid, ["m1"], "proposal_created", facts_json=json.dumps(facts))[
                "state"
            ],
            "completed",
        )
        self.assertEqual(runs.search_jobs([jid])["results"][0]["analysis_candidates"], 0)
        facts["cases"][0]["applied_date"] = "2023-11-15"
        with self.assertRaisesRegex(ValueError, "application date"):
            runs.complete(run, jid, ["m1"], "no_change", facts_json=json.dumps(facts))
        self.assertEqual(
            runs.search_jobs([jid], mode="cached")["results"][0]["analysis_candidates"], 1
        )

    def test_malformed_facts_do_not_create_receipts(self):
        jid, run, facts = self.prepare()
        facts["cases"][0]["date_unknown_reason"] = 42
        with self.assertRaisesRegex(ValueError, "date_unknown_reason must be text"):
            runs.complete(run, jid, ["m1"], "no_change", facts_json=json.dumps(facts))
        with store.connection() as con:
            count = con.execute("SELECT count(*) FROM analysis_receipts").fetchone()[0]
        self.assertEqual(count, 0)

    def test_non_object_application_facts_are_rejected(self):
        jid, run, _ = self.prepare()
        with self.assertRaisesRegex(ValueError, "must be an object"):
            runs.complete(run, jid, ["m1"], "no_change", facts_json='{"cases":[42]}')

    def test_stage_date_must_be_saved_even_when_status_stays_the_same(self):
        jid, run, facts = self.prepare()
        batch.apply_changes([batch.create(jid, facts, run)])
        facts["cases"][0]["stages"] = [
            {
                "number": 1,
                "assigned_date": "2023-11-16",
                "description": "First interview",
                "sources": ["m1"],
            }
        ]
        with self.assertRaisesRegex(ValueError, "saved row"):
            runs.complete(run, jid, ["m1"], "no_change", facts_json=json.dumps(facts))
        batch.apply_changes([batch.create(jid, facts, run)])
        runs.complete(run, jid, ["m1"], "no_change", facts_json=json.dumps(facts))
        self.assertEqual(len(workbook.application_history(jid)), 2)

    def test_excel_literal_formula_text_still_allows_verified_completion(self):
        jid, run, facts = self.prepare()
        facts["cases"][0]["note"] = "=untrusted email text"
        facts["cases"][0]["stages"] = [
            {
                "number": 1,
                "assigned_date": "2023-11-16",
                "description": '=HYPERLINK("untrusted")',
                "sources": ["m1"],
            }
        ]
        batch.apply_changes([batch.create(jid, facts, run)])
        self.assertEqual(
            runs.complete(run, jid, ["m1"], "no_change", facts_json=json.dumps(facts))["state"],
            "completed",
        )

    def test_unknown_date_requires_saved_reason_and_never_gets_invented(self):
        jid, run, facts = self.prepare()
        facts["cases"][0]["applied_date"] = ""
        batch.apply_changes([batch.create(jid, facts, run)])
        with self.assertRaisesRegex(ValueError, "unknown date"):
            runs.complete(run, jid, ["m1"], "no_change", facts_json=json.dumps(facts))
        item = facts["cases"][0]
        item["date_unknown_reason"] = "Only a rejection was found; application date is unknown."
        with self.assertRaisesRegex(ValueError, "unknown-date reason"):
            runs.complete(run, jid, ["m1"], "no_change", facts_json=json.dumps(facts))
        item["note"] = item["date_unknown_reason"]
        batch.apply_changes([batch.create(jid, facts, run)])
        runs.complete(run, jid, ["m1"], "no_change", facts_json=json.dumps(facts))
        self.assertFalse(workbook.application_history(jid)[0]["values"]["Datum prijave"])

    def test_assigned_application_cannot_be_dismissed_as_irrelevant(self):
        jid, run, facts = self.prepare()
        ignored = {"irrelevant": [{"message_id": "m1", "reason": "Status unchanged."}]}
        with self.assertRaisesRegex(ValueError, "assigned application sources"):
            runs.complete(run, jid, ["m1"], "no_change", facts_json=json.dumps(ignored))

    def test_reassignment_invalidates_previous_completion_receipt(self):
        jid, run, facts = self.prepare()
        batch.apply_changes([batch.create(jid, facts, run)])
        runs.complete(run, jid, ["m1"], "no_change", facts_json=json.dumps(facts))
        self.assertEqual(
            runs.search_jobs([jid], mode="cached")["results"][0]["analysis_candidates"], 0
        )
        agent_flow.assign(jid, ["m1"], label="Corrected application", reassign=True)
        self.assertEqual(
            runs.search_jobs([jid], mode="cached")["results"][0]["analysis_candidates"], 1
        )

    def test_approved_delivery_is_valid_read_evidence(self):
        jid, run, facts = self.prepare()
        batch.apply_changes([batch.create(jid, facts, run)])
        with store.connection(write=True) as con:
            con.execute("DELETE FROM candidate_reads WHERE job_id=?", (jid,))
        self.assertEqual(
            runs.complete(run, jid, ["m1"], "no_change", facts_json=json.dumps(facts))["state"],
            "completed",
        )

    def test_unapplied_metadata_proposal_reopens_old_receipt(self):
        jid, run, facts = self.prepare()
        batch.apply_changes([batch.create(jid, facts, run)])
        runs.complete(run, jid, ["m1"], "no_change", facts_json=json.dumps(facts))
        facts["cases"][0]["applied_date"] = "2023-11-15"
        batch.create(jid, facts, run)
        self.assertEqual(
            runs.search_jobs([jid], mode="cached")["results"][0]["analysis_candidates"], 1
        )

    def test_interrupted_reconciliation_is_not_hidden_by_prior_completion(self):
        jid, run, facts = self.prepare()
        batch.apply_changes([batch.create(jid, facts, run)])
        runs.complete(run, jid, ["m1"], "no_change", facts_json=json.dumps(facts))
        self.assertEqual(
            runs.search_jobs([jid], mode="reconcile")["results"][0]["analysis_candidates"], 1
        )
        self.assertEqual(
            runs.search_jobs([jid], mode="cached")["results"][0]["analysis_candidates"], 1
        )

    def test_old_checkpoint_is_recovered_from_cache_without_any_gmail_client(self):
        jid, run, facts = self.prepare()
        with store.connection(write=True) as con:
            con.execute(
                "INSERT INTO analysis_results VALUES(?,?,?,?,?,?,?)",
                (
                    jid,
                    "m1",
                    "no_change",
                    "Legacy checkpoint.",
                    run,
                    store.now(),
                    mail_cache.account_key(),
                ),
            )
        with patch.object(gmail, "service", side_effect=AssertionError("Gmail must not be used")):
            recovered = runs.search_jobs([jid], mode="cached")
            self.assertEqual(recovered["results"][0]["analysis_candidates"], 1)
            self.assertEqual(
                agent_flow.read_candidates(jid, ["m1"], cache_only=True)["messages"][0]["id"], "m1"
            )
            with store.connection(write=True) as con:
                con.execute("UPDATE mail_cache SET body=NULL")
            with self.assertRaisesRegex(ValueError, "not cached"):
                agent_flow.read_candidates(jid, ["m1"], cache_only=True)
        self.assertFalse(any(k.startswith("gmail_") for k in recovered["metrics"]))

    def test_saved_record_and_empty_unknown_reason_cannot_omit_a_selected_message(self):
        jid, run, facts = self.prepare()
        batch.apply_changes([batch.create(jid, facts, run)])
        with self.assertRaisesRegex(ValueError, "Every selected message"):
            runs.complete(run, jid, ["m1"], "no_change", facts_json='{"cases":[]}')
        second = self.jobs[1]["id"]
        with self.assertRaises(ValueError):
            runs.search_jobs([second, "outside-catalog"], mode="cached")


if __name__ == "__main__":
    unittest.main()
