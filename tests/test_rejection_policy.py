import asyncio
import unittest
from dataclasses import replace

from helpers.gmail import AgentFixture

from jobmailgate import runs
from jobmailgate.mcp_server import create_server
from jobmailgate.runtime import current


class RejectionPolicyTests(AgentFixture, unittest.TestCase):
    def test_policy_is_frozen_for_run_and_instructions_are_short(self):
        app = current()
        cfg = app.settings.model_copy(update={"ambiguous_rejection_policy": "fifo"})
        with replace(app, settings=cfg).scope():
            run = runs.search_jobs([self.jobs[0]["id"]])
        self.assertEqual(run["ambiguous_rejection_policy"], "fifo")
        self.assertEqual(run["rejection_policy_version"], 1)
        default = app.settings.model_copy(update={"ambiguous_rejection_policy": "needs_attention"})
        with replace(app, settings=default).scope():
            result = asyncio.run(
                create_server().call_tool(
                    "search_job",
                    {"run_id": run["run_id"], "job_id": self.jobs[0]["id"]},
                )
            )
        self.assertFalse(result.isError, result.structuredContent)
        self.assertEqual(result.structuredContent["ambiguous_rejection_policy"], "fifo")
        self.assertLessEqual(len(create_server().instructions), 1000)
