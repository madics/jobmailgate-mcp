"""CLI and module-launch contracts; no Google API calls."""

import asyncio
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
        async def exercise():
            with tempfile.TemporaryDirectory() as directory:
                env = dict(os.environ, JOB_STATUS_STATE=directory, JOB_STATUS_AUTH=directory)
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
                        self.assertEqual(len(names), 16)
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

        asyncio.run(asyncio.wait_for(exercise(), timeout=30))


if __name__ == "__main__":
    unittest.main()
