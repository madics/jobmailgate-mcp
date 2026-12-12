import asyncio
import unittest
from datetime import datetime, timezone

from helpers.gmail import AgentFixture

from jobmailgate.domain.windows import gmail_after, since_millis
from jobmailgate.header_search import discover
from jobmailgate.mcp_server import create_server


class Windows(AgentFixture, unittest.TestCase):
    def test_offset_and_exact_boundary(self):
        boundary = since_millis("2023-11-14T23:13:20+01:00")
        self.assertEqual(
            boundary,
            int(datetime(2023, 11, 14, 22, 13, 20, tzinfo=timezone.utc).timestamp() * 1000),
        )
        self.assertEqual(gmail_after(boundary), boundary // 1000 - 1)
        for invalid in ("2023-11-14T22:13:20", "tomorrow"):
            with self.assertRaises(ValueError):
                since_millis(invalid)

    def test_invalid_windows_do_not_start_discovery(self):
        async def exercise():
            server = create_server("v2")
            for arguments in (
                {"job_ids": [self.jobs[0]["id"]], "since": "2023-11-14T22:13:20"},
                {"job_ids": [self.jobs[0]["id"]], "since": "2023-11-14T22:13:20Z", "scan": "full"},
                {"job_ids": [self.jobs[0]["id"]], "mode": "cached", "scan": "full"},
            ):
                result = await server.call_tool("search_jobs", arguments)
                self.assertTrue(result.isError)
            self.assertEqual(self.api.calls, [])

        asyncio.run(exercise())

    def test_discovery_checks_exact_metadata_boundary(self):
        at_message = 1700000000000
        found = discover(self.api, self.jobs[0], since_ms=at_message)
        self.assertEqual([x["metadata"]["id"] for x in found["candidates"]], ["m1"])
        self.assertTrue(all("after:" + str(gmail_after(at_message)) in q for q in found["queries"]))
        later = discover(self.api, self.jobs[0], since_ms=at_message + 1)
        self.assertEqual(later["candidates"], [])

    def test_existing_run_rejects_new_window(self):
        async def exercise():
            result = await create_server("v2").call_tool(
                "search_job",
                {
                    "job_id": self.jobs[0]["id"],
                    "run_id": "existing",
                    "since": "2023-01-01T00:00:00Z",
                },
            )
            self.assertTrue(result.isError)
            self.assertEqual(self.api.calls, [])

        asyncio.run(exercise())
