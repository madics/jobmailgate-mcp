"""CLI and module-launch contracts; no Google API calls."""

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from mcp import ClientSession, McpError, StdioServerParameters, types
from mcp.client.stdio import stdio_client

ROOT = Path(__file__).resolve().parent.parent


class CommandLine(unittest.TestCase):
    def test_help_lists_setup_and_runtime_commands(self):
        result = subprocess.run(
            [sys.executable, "-m", "jobmailgate", "--help"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        for command in ("serve", "auth", "sheets-auth", "sheets-check", "sheets-verify", "review"):
            self.assertIn(command, result.stdout)

    def test_default_logs_are_outside_repository(self):
        with tempfile.TemporaryDirectory() as directory:
            env = dict(os.environ, JOB_STATUS_STATE=directory)
            env.pop("JOB_STATUS_LOG", None)
            result = subprocess.run(
                [sys.executable, "-c", "from jobmailgate import config; print(config.LOG)"],
                cwd=ROOT,
                env=env,
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(Path(result.stdout.strip()), Path(directory).resolve() / "logs")

    def test_module_serve_discovers_tools_without_google_authorization(self):
        for detail in ("detailed", "compact"):
            with self.subTest(detail=detail):
                asyncio.run(asyncio.wait_for(self.exercise_stdio(detail), timeout=30))

    async def exercise_stdio(self, detail):
        async def exercise():
            with tempfile.TemporaryDirectory() as directory:
                env = dict(
                    os.environ,
                    JOBMAILGATE_STATE=directory,
                    JOBMAILGATE_AUTH=directory,
                    JOBMAILGATE_LOG=directory,
                    JOBMAILGATE_RESPONSE_DETAIL=detail,
                )
                params = StdioServerParameters(
                    command=sys.executable,
                    args=["-m", "jobmailgate", "serve"],
                    cwd=str(ROOT),
                    env=env,
                )
                async with stdio_client(params) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        result = await session.list_tools()
                        names = {tool.name for tool in result.tools}
                        self.assertEqual(len(names), 18)
                        self.assertIn("search_job", names)
                        self.assertIn("propose_changes", names)
                        self.assertTrue(
                            {"search_jobs", "complete_job_analysis", "apply_changes"} <= names
                        )
                        with self.assertRaises(McpError) as unknown:
                            await session.call_tool("missing_tool", {})
                        self.assertEqual(unknown.exception.error.code, types.INVALID_PARAMS)
                        invalid = await session.call_tool("search_jobs", {"job_ids": []})
                        self.assertTrue(invalid.isError)
                        self.assertEqual(
                            invalid.structuredContent["error"]["code"], "invalid_input"
                        )
                        status = await session.call_tool("get_workspace_status", {})
                        self.assertFalse(status.isError)
                        for response in (status, invalid):
                            data = response.structuredContent
                            self.assertEqual(json.loads(response.content[0].text), data)
                            self.assertEqual("trace" in data, detail == "detailed")
                            self.assertEqual("trace_id" in data, detail == "compact")

        await exercise()


if __name__ == "__main__":
    unittest.main()
