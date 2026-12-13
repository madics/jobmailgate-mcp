"""Run with an isolated wheel-installed interpreter, outside the checkout."""

import asyncio
import json
import os
import subprocess
import sys
import tempfile
from importlib.metadata import version
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main() -> None:
    assert version("jobmailgate-mcp") == "0.4.0"
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        config = root / "config.json"
        config.write_text(
            json.dumps(
                {
                    "backend": "xlsx",
                    "workbook": str(root / "unused.xlsx"),
                    "state": str(root / "state"),
                    "auth": str(root / "auth"),
                    "log": str(root / "logs"),
                }
            )
        )
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("JOBMAILGATE_", "JOB_STATUS_", "GOOGLE_"))
        }
        for command in ("jobmailgate", "jobtracker"):
            executable = Path(sys.executable).parent / (
                command + (".exe" if os.name == "nt" else "")
            )
            result = subprocess.run(
                [str(executable), "--help"],
                cwd=root,
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )
            assert result.returncode == 0, result.stderr
            assert "JobMailGate MCP" in result.stdout
        for module, api, count, expected_names in [
            ("jobmailgate", "v1", 14, {"propose_excel_changes"}),
            ("jobmailgate", "v2", 22, {"propose_changes_batch", "start_search", "resume_search"}),
            ("jobtracker", "v1", 14, {"propose_excel_changes"}),
            ("jobtracker", "v2", 22, {"propose_changes_batch", "start_search", "resume_search"}),
        ]:
            params = StdioServerParameters(
                command=sys.executable,
                args=["-m", module, "--config", str(config), "serve", "--api-version", api],
                cwd=str(root),
                env=env,
            )
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    initialized = await session.initialize()
                    assert initialized.serverInfo.name == "JobMailGate MCP"
                    tools = await session.list_tools()
                    names = {tool.name for tool in tools.tools}
                    assert len(names) == count, (module, api, names)
                    assert expected_names <= names, (module, api, expected_names - names)
    print(
        "JobMailGate wheel: new and legacy launchers discover both MCP interfaces without credentials."
    )


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(main(), timeout=120))
