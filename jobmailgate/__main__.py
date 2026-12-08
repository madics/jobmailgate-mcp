"""Local setup, MCP serving and optional review commands."""

import argparse
import json
from pathlib import Path
from typing import Any


def main() -> None:
    parser = argparse.ArgumentParser(prog="jobmailgate", description="JobMailGate MCP")
    parser.add_argument("--config", type=Path, help="Explicit JSON configuration file")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in {
        "serve": "Serve MCP tools over stdio (for MCP clients)",
        "doctor": "Check local setup and optionally verify online access",
        "auth": "Authorize read-only Gmail access",
        "sheets-auth": "Authorize the configured Google Sheets document",
        "sheets-check": "Validate Google Sheets access without writes",
        "sheets-verify": "Create and modify a test copy to verify Sheets writes",
        "review": "Open the optional local review and correction interface",
    }.items():
        command = commands.add_parser(name, help=help_text)
        if name == "serve":
            command.add_argument("--api-version", choices=("v1", "v2"), default="v2")
        elif name == "doctor":
            command.add_argument("--online", action="store_true")
    args = parser.parse_args()
    from .runtime import create_application
    from .settings import Settings

    if args.command == "doctor":
        from .application.diagnostics import doctor
        from .runtime import Application

        try:
            settings = Settings.load(args.config)
        except (OSError, ValueError):
            print(json.dumps({"ok": False, "checks": {"configuration": "failed"}}))
            raise SystemExit(1) from None
        with Application(settings).scope():
            result = doctor(args.online)
        print(json.dumps(result))
        raise SystemExit(0 if result["ok"] else 1)

    app = create_application(Settings.load(args.config))
    with app.scope():
        dispatch(args)


def dispatch(args: Any) -> None:
    if args.command == "serve":
        from .mcp_server import main as serve

        serve(args.api_version)
    elif args.command == "auth":
        from . import gmail

        gmail.service(interactive=True)
        print("Authorization succeeded.")
    elif args.command == "sheets-auth":
        from . import sheets_auth

        sheets_auth.authorize()
    elif args.command == "sheets-check":
        from . import sheets

        data = sheets.snapshot()
        main_sheet = sheets.main_sheet(data)
        print(
            f"Document validated: {data['spreadsheetId']}; job sheet ID: {main_sheet['properties']['sheetId']}; jobs: {len(sheets.rows(data))}. No cells changed."
        )
    elif args.command == "sheets-verify":
        from . import sheets_verify

        sheets_verify.run()
    else:
        from . import ui

        ui.run()


if __name__ == "__main__":
    main()
