"""Compatibility launcher for existing MCP client configurations."""

from jobmailgate.mcp_server import *  # noqa: F403
from jobmailgate.mcp_server import main

if __name__ == "__main__":
    main()
