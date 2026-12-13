import asyncio
import unittest
from unittest.mock import patch

from helpers.gmail import AgentFixture

from jobmailgate import runs
from jobmailgate.mcp_server import create_server


class WorkspaceStatusTests(AgentFixture, unittest.TestCase):
    def test_offline_status_distinguishes_unknown_and_completed_scans(self):
        async def read(**arguments):
            with patch("jobmailgate.gmail.service", side_effect=AssertionError("network")):
                return await create_server("v2").call_tool("get_workspace_status", arguments)

        initial = asyncio.run(read())
        self.assertFalse(initial.isError, initial.structuredContent)
        self.assertIsNone(initial.structuredContent["discovery"]["last_successful_at"])
        self.assertIsNone(initial.structuredContent["analysis"]["last_completed_at"])
        self.assertIsNone(initial.structuredContent["writes"]["last_confirmed_at"])
        runs.search_jobs([self.jobs[0]["id"]])
        after = asyncio.run(read())
        self.assertIsNotNone(after.structuredContent["discovery"]["last_successful_at"])
        self.assertIsNone(after.structuredContent["writes"]["last_confirmed_at"])
        self.assertGreater(after.structuredContent["unfinished_run_count"], 0)
        self.assertEqual(after.structuredContent["unfinished_runs"], [])
        details = asyncio.run(read(view="details"))
        self.assertTrue(details.structuredContent["unfinished_runs"])
