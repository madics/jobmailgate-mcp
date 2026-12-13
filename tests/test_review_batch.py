import asyncio
import unittest
from unittest.mock import patch

from helpers.gmail import AgentFixture

from jobmailgate import mail_cache, runs
from jobmailgate.mcp_server import create_server


class ReviewBatchTests(AgentFixture, unittest.TestCase):
    def test_paginates_saved_headers_and_authorizes_run(self):
        run = runs.search_jobs([job["id"] for job in self.jobs])
        run_id = run["run_id"]
        server = create_server()

        async def exercise():
            first = await server.call_tool("get_review_batch", {"run_id": run_id, "limit": 1})
            self.assertFalse(first.isError, first.structuredContent)
            body = first.structuredContent
            self.assertEqual(len(body["candidates"]), 1)
            self.assertNotIn("clean_body", body["candidates"][0])
            second = await server.call_tool(
                "get_review_batch", {"run_id": run_id, "cursor": body["next_cursor"], "limit": 1}
            )
            self.assertFalse(second.isError, second.structuredContent)
            final = second.structuredContent
            self.assertNotEqual(body["candidates"][0]["job_id"], final["candidates"][0]["job_id"])
            self.assertIsNone(final["next_cursor"])
            with patch.object(mail_cache, "account_key", return_value="another-account"):
                result = await server.call_tool("get_review_batch", {"run_id": run_id})
            self.assertTrue(result.isError)

        self.api.calls.clear()
        asyncio.run(exercise())
        self.assertEqual(self.api.calls, [])

    def test_empty_saved_run_returns_no_continuation(self):
        run = runs.search_jobs([self.jobs[0]["id"]], mode="cached")
        result = asyncio.run(
            create_server().call_tool("get_review_batch", {"run_id": run["run_id"]})
        )
        self.assertFalse(result.isError, result.structuredContent)
        self.assertEqual(result.structuredContent["candidates"], [])
        self.assertIsNone(result.structuredContent["next_cursor"])

    def test_compact_window_includes_carried_unfinished_evidence(self):
        job_id = self.jobs[0]["id"]
        runs.search_jobs([job_id], since="2023-11-13T00:00:00Z")
        current = runs.search_jobs([job_id], since="2023-11-13T00:00:00Z")
        server = create_server()

        async def exercise():
            args = {"run_id": current["run_id"], "view": "compact"}
            window = await server.call_tool(
                "get_review_batch", {**args, "candidate_scope": "window_unfinished"}
            )
            self.assertFalse(window.isError, window.structuredContent)
            self.assertEqual(
                window.structuredContent["candidates"],
                [
                    {
                        "job_id": job_id,
                        "message_id": "m1",
                        "internal_date": "1700000000000",
                        "sender": "jobs@acme.com",
                        "subject": "Software Engineer",
                        "inclusion_reason": "previously_discovered",
                    }
                ],
            )
            for filters in [
                {"candidate_scope": "new"},
                {"candidate_scope": "window_unfinished", "received_after": "2023-11-14T22:13:20Z"},
            ]:
                answer = await server.call_tool("get_review_batch", {**args, **filters})
                self.assertFalse(answer.isError, answer.structuredContent)
                self.assertEqual(answer.structuredContent["candidates"], [])

        asyncio.run(exercise())
