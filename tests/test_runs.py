import json
import unittest
from unittest.mock import patch

from helpers.gmail import AgentFixture, FakeRequest
from openpyxl import load_workbook

from jobmailgate import agent_flow, batch, config, mail_cache, matching, runs, store, ui, workbook


class DiscoveryRuns(AgentFixture, unittest.TestCase):
    def irrelevant(self):
        return json.dumps(
            {
                "irrelevant": [
                    {"message_id": "m1", "reason": "No recruitment facts in this fixture message."}
                ]
            }
        )

    def test_unexpected_discovery_error_is_sanitized_and_persisted(self):
        jid = self.jobs[0]["id"]
        with patch.object(agent_flow, "search", side_effect=RuntimeError("secret provider detail")):
            result = runs.search_jobs([jid])
        self.assertEqual(result["results"][0]["error"], "Internal error. Inspect the trace log.")
        self.assertNotIn("secret provider detail", str(runs.status(result["run_id"])))

    def test_119_jobs_one_catalog_read_and_shared_metadata(self):
        wb = load_workbook(config.WORKBOOK)
        for n in range(117):
            wb.active.append(
                ["Acme", "Engineer " + str(n), "https://example.test/" + str(n), "3 Cekam"]
            )
        wb.save(config.WORKBOOK)
        jobs = workbook.refresh()[0]
        with patch.object(workbook, "rows", wraps=workbook.rows) as read:
            result = runs.search_jobs([j["id"] for j in jobs])
        self.assertEqual(read.call_count, 1)
        self.assertEqual(len(result["results"]), 119)
        self.assertTrue(all(r["state"] == "discovered" for r in result["results"]))
        metadata = [
            k for kind, k in self.api.calls if kind == "get" and k.get("format") == "metadata"
        ]
        self.assertEqual(len(metadata), 1)
        queries = [k["q"] for kind, k in self.api.calls if kind == "list"]
        self.assertEqual(len(queries), len(set(queries)))
        self.assertEqual(result["metrics"]["unique_messages"], 1)

    def test_read_is_not_analysis_and_completed_is_not_returned_again(self):
        jid = self.jobs[0]["id"]
        run = runs.search_jobs([jid])["run_id"]
        agent_flow.read_candidates(jid, ["m1"])
        second = runs.search_jobs([jid])
        self.assertEqual(second["results"][0]["analysis_candidates"], 1)
        runs.complete(run, jid, ["m1"], "no_change", "No newer decision.", self.irrelevant())
        self.api.calls.clear()
        third = runs.search_jobs([jid])
        self.assertEqual(third["results"][0]["analysis_candidates"], 0)
        self.assertFalse([k for kind, k in self.api.calls if kind == "get"])
        agent_flow.read_candidates(jid, ["m1"])
        self.assertFalse([k for kind, k in self.api.calls if kind == "get"])
        self.assertEqual(runs.list_headers(third["run_id"], jid)["total"], 0)
        reconciliation = runs.search_jobs([jid], mode="reconcile")
        self.assertEqual(reconciliation["results"][0]["analysis_candidates"], 1)

    def test_checkpoint_scope_and_unread_messages_are_rejected(self):
        jid = self.jobs[0]["id"]
        run = runs.search_jobs([jid])["run_id"]
        with self.assertRaises(ValueError):
            runs.complete(run, jid, ["m1"], "no_change")
        with self.assertRaises(ValueError):
            runs.list_headers(run, self.jobs[1]["id"])
        with self.assertRaises(ValueError):
            runs.complete(run, jid, ["unrelated"], "no_change")
        agent_flow.read_candidates(jid, ["m1"])
        with self.assertRaises(ValueError):
            runs.complete(run, jid, ["m1"], "proposal_created")
        result = runs.complete(run, jid, ["m1"], "needs_attention", "Two roles are plausible.")
        self.assertEqual(result["state"], "needs_attention")
        self.assertEqual(runs.search_jobs([jid])["results"][0]["analysis_candidates"], 1)

    def test_documented_header_only_no_change_does_not_read_body(self):
        jid = self.jobs[0]["id"]
        run = runs.search_jobs([jid])["run_id"]
        self.api.calls.clear()
        result = runs.complete(
            run,
            jid,
            ["m1"],
            "no_change",
            "Header establishes this is a product newsletter, not an application.",
            self.irrelevant(),
        )
        self.assertEqual(result["state"], "completed")
        self.assertFalse(self.api.calls)
        self.assertEqual(runs.search_jobs([jid])["results"][0]["analysis_candidates"], 0)

    def test_scoped_cache_does_not_allow_unrelated_body_reads(self):
        jid = self.jobs[0]["id"]
        runs.search_jobs([jid])
        agent_flow.read_candidates(jid, ["m1"])
        with self.assertRaises(ValueError):
            agent_flow.read_candidates(self.jobs[1]["id"], ["m1"])

    def test_html_only_rejection_survives_plain_footer_and_deduplicates(self):
        body = matching.body_text(
            {
                "bodies": [
                    {
                        "mimeType": "text/plain",
                        "text": "Your update\nRecommended jobs for you\nOther role",
                    },
                    {
                        "mimeType": "text/html",
                        "text": '<p>Your update</p><p>We will not proceed with your application.</p><div class="recommended-jobs">Other role</div>',
                    },
                ]
            }
        )
        self.assertIn("We will not proceed", body)
        self.assertEqual(body.count("Your update"), 1)
        self.assertNotIn("Other role", body)

    def test_excel_group_writes_once_preserves_case_rows(self):
        jid = self.jobs[0]["id"]
        run = runs.search_jobs([jid])["run_id"]
        agent_flow.read_candidates(jid, ["m1"])
        assignment = agent_flow.assign(jid, ["m1"], label="First")
        payload = {
            "job_status": "1 U toku",
            "cases": [
                {"id": assignment["case_id"], "sources": ["m1"], "status": "1 U toku", "stages": []}
            ],
        }
        pid = batch.create(jid, payload, run)
        result = batch.apply_changes([pid])
        self.assertEqual(result["results"][0]["state"], "applied")
        self.assertEqual(workbook.job(jid)["status"], "1 U toku")
        self.assertEqual(batch.apply_changes([pid])["results"][0]["state"], "applied")
        self.assertEqual(len(workbook.application_history(jid)), 1)
        # Simulate an exit after replacing the file but before recording success.
        journal = next(config.STATE.glob("excel-batch-*.json"))
        saved = json.loads(journal.read_text())
        saved["outcome"] = "sending"
        journal.write_text(json.dumps(saved))
        with store.connection(write=True) as con:
            con.execute("UPDATE proposals SET state='pending' WHERE id=?", (pid,))
        backups = list(config.WORKBOOK.parent.glob("*.backup.xlsx"))
        result = batch.apply_changes([pid])
        self.assertEqual(result["results"][0]["state"], "applied")
        self.assertEqual(list(config.WORKBOOK.parent.glob("*.backup.xlsx")), backups)

    def test_query_failure_isolated_and_not_reported_as_no_candidates(self):
        original = self.api.list
        calls = [0]

        def fail_once(**kwargs):
            calls[0] += 1
            if calls[0] == 1:
                raise OSError("temporary Gmail outage")
            return original(**kwargs)

        with patch.object(self.api, "list", side_effect=fail_once):
            result = runs.search_jobs([j["id"] for j in self.jobs])
        self.assertEqual(result["results"][0]["state"], "error")
        self.assertNotIn("total_candidates", result["results"][0])
        self.assertEqual(result["results"][1]["state"], "discovered")
        response = ui.app.test_client().get(
            "/",
            query_string={"key": ui.key, "job_id": self.jobs[0]["id"]},
            headers={"Host": f"127.0.0.1:{ui.port}"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("Internal error. Inspect the trace log.", response.get_data(as_text=True))

    def test_account_change_invalidates_old_run_and_cache_namespace(self):
        jid = self.jobs[0]["id"]
        with patch.object(mail_cache, "account_key", return_value="first-account"):
            run = runs.search_jobs([jid])["run_id"]
            agent_flow.read_candidates(jid, ["m1"])
            runs.complete(run, jid, ["m1"], "no_change", facts_json=self.irrelevant())
        self.api.calls.clear()
        with patch.object(mail_cache, "account_key", return_value="second-account"):
            with self.assertRaisesRegex(ValueError, "another document or Gmail"):
                runs.list_headers(run, jid)
            result = runs.search_jobs([jid])
            self.assertEqual(result["results"][0]["analysis_candidates"], 1)
            self.assertEqual(
                sum(kind == "get" and k.get("format") == "metadata" for kind, k in self.api.calls),
                1,
            )

    def test_known_thread_uses_minimal_without_refetching_metadata(self):
        jid = self.jobs[0]["id"]
        run = runs.search_jobs([jid])["run_id"]
        agent_flow.read_candidates(jid, ["m1"])
        case = agent_flow.assign(jid, ["m1"], label="First")["case_id"]
        facts = {
            "cases": [{"id": case, "applied_date": "2023-11-14", "sources": ["m1"], "stages": []}]
        }
        batch.apply_changes([batch.create(jid, facts, run)])
        runs.complete(run, jid, ["m1"], "no_change", facts_json=json.dumps(facts))
        original = self.api.get

        def get(**kwargs):
            if kwargs.get("format") == "minimal":
                self.api.calls.append(("get", kwargs))
                return FakeRequest({"messages": [{"id": "m1", "labelIds": ["INBOX"]}]})
            return original(**kwargs)

        self.api.calls.clear()
        with patch.object(self.api, "get", side_effect=get):
            result = runs.search_jobs([jid])
        self.assertEqual(result["results"][0]["analysis_candidates"], 0)
        self.assertTrue(
            any(k.get("format") == "minimal" for kind, k in self.api.calls if kind == "get")
        )
        self.assertFalse(
            any(
                k.get("format") in ("metadata", "full")
                for kind, k in self.api.calls
                if kind == "get"
            )
        )
