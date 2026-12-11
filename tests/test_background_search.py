"""Exercise continuation through the actual stdio transport with a fake Gmail API."""

import asyncio
import json
import os
import sys
import tempfile
import unittest
from contextlib import asynccontextmanager
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from openpyxl import Workbook

SERVER = """
import os
import time
from pathlib import Path
from unittest.mock import patch

from jobmailgate import gmail
from jobmailgate.entrypoints.mcp import main

root = Path(os.environ["SEARCH_TEST_ROOT"])

class FakeGmail:
    def users(self):
        return self

    def messages(self):
        return self

    def list(self, **arguments):
        query = arguments["q"]
        with (root / "queries").open("a", encoding="utf-8") as queries:
            queries.write(query + chr(10))
        if "SecondCompany" in query:
            if os.environ["SEARCH_TEST_BLOCK"] == "true":
                (root / "blocked").touch()
                time.sleep(120)
            if (root / "fail").exists():
                raise OSError("synthetic provider failure")
        return self

    def execute(self):
        return {"messages": []}

with patch.object(gmail, "service", return_value=FakeGmail()):
    main()
"""


@asynccontextmanager
async def client(root: Path, *, block: bool = False, other_auth: bool = False):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("JOBMAILGATE_", "JOB_STATUS_"))}
    env.update(
        JOBMAILGATE_CONFIG=str(root / "configuration.json"),
        JOBMAILGATE_AUTH=str(root / ("other-auth" if other_auth else "auth")),
        SEARCH_TEST_ROOT=str(root),
        SEARCH_TEST_BLOCK="true" if block else "false",
    )
    args = StdioServerParameters(command=sys.executable, args=["-c", SERVER], env=env)
    async with stdio_client(args) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            yield session


class BackgroundSearch(unittest.TestCase):
    def test_progress_restart_and_targeted_retry(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            book = Workbook()
            book.active.append(["Firma", "Naslov oglasa ili rola", "Link", "Status"])
            for index, company in enumerate(("FirstCompany", "SecondCompany", "ExcludedCompany")):
                book.active.append(
                    [
                        company,
                        "Engineer",
                        f"https://example.com/{index}",
                        "Closed" if index == 2 else "Open",
                    ]
                )
            book.save(root / "jobs.xlsx")
            (root / "configuration.json").write_text(
                json.dumps(
                    {
                        "backend": "xlsx",
                        "workbook": str(root / "jobs.xlsx"),
                        "state": str(root / "state"),
                        "log": str(root / "log"),
                    }
                ),
                encoding="utf-8",
            )
            asyncio.run(self.exercise(root))

    async def exercise(self, root):
        async def call(session, name, **args):
            outcome = await asyncio.wait_for(session.call_tool(name, args), timeout=15)
            self.assertFalse(outcome.isError, outcome.structuredContent)
            return outcome.structuredContent

        async def wait_completed(session, run_id):
            for _ in range(60):
                report = await call(session, "get_run_status", run_id=run_id)
                if report["search_progress"]["state"] == "completed":
                    return report["search_progress"]
                await asyncio.sleep(0.1)
            self.fail("Discovery did not complete")

        async with client(root, block=True) as session:
            started = await call(session, "start_search", exclude_statuses=["Closed"])
            run_id = started["run_id"]
            self.assertEqual(started["selected_count"], 2)
            for _ in range(100):
                if (root / "blocked").exists():
                    break
                await asyncio.sleep(0.1)
            self.assertTrue((root / "blocked").exists())
            status = await call(session, "get_run_status", run_id=run_id)
            self.assertEqual(status["results"], [])
            progress = status["search_progress"]
            self.assertEqual(
                (progress["state"], progress["succeeded"], progress["remaining"]), ("running", 1, 1)
            )
            workspace = await call(session, "get_workspace_status")
            self.assertIn({"run_id": run_id, "state": "running"}, workspace["active_search_runs"])
            duplicate = await call(session, "resume_search", run_id=run_id)
            self.assertEqual(duplicate["search_progress"]["state"], "running")
            early = await session.call_tool("get_review_batch", {"run_id": run_id})
            self.assertTrue(early.isError)

        async with client(root, other_auth=True) as session:
            unauthorized = await session.call_tool("resume_search", {"run_id": run_id})
            self.assertTrue(unauthorized.isError)

        first_calls = (root / "queries").read_text().count("FirstCompany")
        (root / "fail").touch()
        async with client(root) as session:
            before = await call(session, "get_workspace_status")
            self.assertIn({"run_id": run_id, "state": "interrupted"}, before["active_search_runs"])
            await call(session, "resume_search", run_id=run_id)
            failed = await wait_completed(session, run_id)
            self.assertEqual((failed["succeeded"], failed["failed"]), (1, 1))
            self.assertEqual(len(failed["failed_job_ids"]), 1)
            (root / "fail").unlink()
            await call(session, "resume_search", run_id=run_id, retry_failed=True)
            recovered = await wait_completed(session, run_id)
            self.assertEqual((recovered["succeeded"], recovered["failed"]), (2, 0))
            details = await call(session, "get_run_status", run_id=run_id, include_results=True)
            self.assertEqual(len(details["results"]), 2)
            self.assertIn("total_ms", details["metrics"])
            workspace = await call(session, "get_workspace_status")
            self.assertEqual(
                workspace["latest_search_run"], {"run_id": run_id, "state": "completed"}
            )
            page = await call(session, "get_review_batch", run_id=run_id)
            self.assertEqual(page["candidates"], [])
        queries = (root / "queries").read_text()
        self.assertEqual(queries.count("FirstCompany"), first_calls)
        self.assertNotIn("ExcludedCompany", queries)
