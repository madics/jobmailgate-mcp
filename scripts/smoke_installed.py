"""Run with an isolated wheel-installed interpreter, outside the checkout."""

import asyncio
import json
import os
import sys
import tempfile
from importlib.metadata import version
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main() -> None:
    assert version("job-application-tracker-mcp") == "0.2.0"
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
        env = {k: v for k, v in os.environ.items() if not k.startswith(("JOB_STATUS_", "GOOGLE_"))}
        for api, count, name in [
            ("v1", 14, "propose_excel_changes"),
            ("v2", 15, "propose_changes"),
        ]:
            params = StdioServerParameters(
                command=sys.executable,
                args=["-m", "jobtracker", "--config", str(config), "serve", "--api-version", api],
                cwd=str(root),
                env=env,
            )
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = await session.list_tools()
                    assert len(tools.tools) == count
                    assert name in {tool.name for tool in tools.tools}
    print("Installed wheel: both MCP interfaces discovered without credentials.")


if __name__ == "__main__":
    asyncio.run(asyncio.wait_for(main(), timeout=60))
