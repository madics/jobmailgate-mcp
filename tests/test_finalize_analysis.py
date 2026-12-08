import asyncio
import unittest
from unittest.mock import patch

from helpers.gmail import AgentFixture, FakeRequest, FakeUsers
from helpers.sheets import SheetsFixture
from test_prepare_analysis import case_item

from jobmailgate import config, runs, store
from jobmailgate.mcp_server import create_server


class ExcelFinalizationTests(AgentFixture, unittest.TestCase):
    def test_write_survives_verification_failure_and_retry_only_verifies(self):
        jid = self.jobs[0]["id"]
        run = runs.search_jobs([jid])["run_id"]

        async def exercise():
            server = create_server()
            result = await server.call_tool(
                "read_candidate_messages",
                {
                    "run_id": run,
                    "job_id": jid,
                    "message_ids": ["m1"],
                },
            )
            self.assertFalse(result.isError)
            response = await server.call_tool(
                "prepare_analysis_batch",
                {
                    "run_id": run,
                    "items": [case_item(jid, "request")],
                },
            )
            plan = response.structuredContent["results"][0]
            self.assertEqual(plan["state"], "prepared", plan)
            args = {"proposal_ids": [plan["proposal_id"]]}
            with (
                self.assertLogs("jobmailgate.application.finalize_analysis", level="ERROR"),
                patch.object(runs, "complete", side_effect=ValueError("verification failed")),
            ):
                initial = await server.call_tool("apply_changes", args)
            outcome = initial.structuredContent["results"][0]
            self.assertEqual(outcome["state"], "applied")
            self.assertEqual(outcome["analysis_state"], "applied_unfinished")
            self.assertEqual(outcome["analysis_id"], plan["analysis_id"])
            before = config.WORKBOOK.read_bytes()
            with patch(
                "jobmailgate.application.writes.backend", side_effect=AssertionError("replay")
            ):
                resume = await server.call_tool("apply_changes", args)
            self.assertFalse(resume.isError, resume.structuredContent)
            self.assertEqual(resume.structuredContent["results"][0]["analysis_state"], "completed")
            self.assertEqual(config.WORKBOOK.read_bytes(), before)

        asyncio.run(exercise())
        self.assertEqual(runs.status(run)["results"][0]["state"], "completed")


class SheetsFinalizationTests(SheetsFixture, unittest.TestCase):
    async def prepare(self, server):
        class Mailbox(FakeUsers):
            def list(self, **_):
                return FakeRequest({"messages": [{"id": "unrelated"}]})

            def get(self, **kwargs):
                return FakeRequest(dict(super().get(**kwargs).execute(), id="unrelated"))

        jid = self.job["id"]
        with patch("jobmailgate.gmail.service", return_value=Mailbox()):
            run = runs.search_jobs([jid])["run_id"]
        item = {
            "request_id": "request",
            "job_id": jid,
            "message_ids": ["unrelated"],
            "facts": {"irrelevant": [{"message_id": "unrelated", "reason": "Unrelated role"}]},
            "changes": {"job_status": "4 Odbili me"},
        }

        prepared = await server.call_tool(
            "prepare_analysis_batch", {"run_id": run, "items": [item]}
        )
        plan = prepared.structuredContent["results"][0]
        self.assertEqual(plan["state"], "prepared", plan)
        return run, {"proposal_ids": [plan["proposal_id"]]}

    def test_linked_sheets_write_finalizes_once(self):
        async def exercise():
            server = create_server()
            run, args = await self.prepare(server)
            response = await server.call_tool("apply_changes", args)
            self.assertFalse(response.isError, response.structuredContent)
            self.assertEqual(
                response.structuredContent["results"][0]["analysis_state"], "completed"
            )
            self.assertEqual(runs.status(run)["results"][0]["state"], "completed")

        asyncio.run(exercise())
        self.assertEqual(len(self.api.batches), 1)

    def test_uncertain_write_keeps_linked_analysis_unfinished(self):
        async def exercise():
            server = create_server()
            run, args = await self.prepare(server)
            self.api.failure = "before"
            response = await server.call_tool("apply_changes", args)
            self.assertFalse(response.isError, response.structuredContent)
            result = response.structuredContent["results"][0]
            self.assertEqual((result["state"], result["analysis_state"]), ("uncertain", "pending"))
            self.assertNotEqual(runs.status(run)["results"][0]["state"], "completed")

        asyncio.run(exercise())
        self.assertEqual(len(self.api.batches), 1)

    def test_format_changes_stay_unfinished_across_retries(self):
        async def exercise():
            server = create_server()
            _, args = await self.prepare(server)
            with patch(
                "jobmailgate.adapters.sheets_writer.verify_presentation", return_value=False
            ):
                initial = await server.call_tool("apply_changes", args)
            with patch(
                "jobmailgate.application.writes.backend", side_effect=AssertionError("replay")
            ):
                retry = await server.call_tool("apply_changes", args)
            for reply in (initial, retry):
                outcome = reply.structuredContent["results"][0]
                self.assertEqual(outcome["state"], "applied_format_changed")
                self.assertEqual(outcome["analysis_state"], "format_changed")

        asyncio.run(exercise())
        self.assertEqual(len(self.api.batches), 1)
        with store.connection() as con:
            self.assertEqual(con.execute("SELECT count(*) FROM analysis_receipts").fetchone()[0], 0)
