# Upgrading JobMailGate and recovering failures

## JobMailGate naming

The project is now **JobMailGate MCP**, the distribution is `jobmailgate-mcp`, and the Python package and console command are `jobmailgate`. Install the renamed checkout with `uv sync --locked` or `uv tool install . --python 3.13`.

Existing `jobtracker` commands, `python -m jobtracker`, Python imports under `jobtracker`, and `server.py` remain supported. Legacy Python imports resolve to the same implementation modules, including shared settings and state. MCP tool names and arguments are unaffected by the branding change.

New configuration uses `jobmailgate.json` and `JOBMAILGATE_*` environment variables. Legacy `job-status.json` files, `JOB_STATUS_*` variables and existing `job-status-mcp` data directories are still honored. Existing tokens, document bindings, source identity hashes, databases, application IDs and journals are retained. See [setup](setup.md) for precedence. A repository folder rename does not update absolute paths in external client configurations; point new setups at `jobmailgate-mcp` and preserve explicit workbook/state paths in existing installations.

## Before upgrading

1. Stop old MCP and review processes so two application versions do not use the same state concurrently.
2. Back up your current state, log and authentication directories. Keep the existing configuration and source identity.
3. Install the new checkout. Decide whether the client should use default v2 or explicit `serve --api-version v1`.
4. For a dry run, copy your database using SQLite's backup API into a separate directory and set `JOBMAILGATE_STATE` to that copy. Do not copy a live database file without its WAL context using a plain filesystem copy.
5. Run the offline checks and `sheets-verify` against a disposable copy before using the upgraded server for production changes.

## Automatic database upgrade

Startup detects an unversioned 0.1 database and adopts it without resetting IDs, cases, assignments, receipts, proposals or journals. Existing state is backed up into `STATE/database-backups/schema-VERSION-UNIQUE.sqlite3` before a schema change. Migration steps and schema-version updates run transactionally. A failure rolls back, retains the backup and stops startup. Newer unsupported schemas are refused.

Schema version 2 makes account identity part of analysis-result identity and adds query indexes. Existing rows with unknown accounts are retained without being trusted as current-account completion. Tokens and spreadsheet contents are not migrated.

An old pending proposal is never automatically applied or rewritten. V1/v2 transport selection does not bypass legacy fingerprint or recovery checks.

## Client changes

V2 renames `propose_excel_changes` to `propose_changes`; pass a `proposal` object instead of `proposal_json`. Completion uses a `facts` object instead of `facts_json`. Query saved runs through `get_run_status(run_id)` rather than `search_all_jobs(run_id=...)`. Structured errors replace fatal string errors. All current tool details are in [tools](tools.md).

For the background discovery interface, restart the MCP connection and confirm
that `start_search` and `resume_search` are exposed. Existing synchronous runs
can still be inspected with `get_run_status`. New background runs retain the
catalog selection and time window across restarts.

V1 remains available as a compatibility interface. Restart the MCP process after changing its API-version argument.

## Uncertain writes

Do not retry by constructing new proposals. Inspect the returned proposal/batch IDs and trace, then let the recovery path compare the recorded plan against the document. Already-applied writes are acknowledged without replay. An unresolved plan blocks further writes. `applied_format_changed` means values were saved and presentation needs inspection.

For an interrupted analysis, inspect the saved run and pending proposals, then resume the run or recover discovered candidates with cached mode. Reading a message alone never marks its facts as saved.

**Never restore an older database over newer successful writes.** First stop processes, preserve both states, inspect the destination and journals, and reconcile the actual outcome. A database backup is not an automatic undo operation for Google Sheets.
## Upgrade to 0.3.0

Stop existing server processes and back up the configured state directory before
upgrading. Start the new server, run `jobmailgate doctor`, and verify the JobMailGate
API v2 schemas in the MCP client. You can run `jobmailgate doctor --online` to check
Gmail and configured Sheets access without writing to the document. The application
backs up the SQLite database before a schema migration as well.

V2 starts a scoped baseline when it has no trustworthy checkpoint or candidate
header provenance for the current source and authorization. Old records stay in
the database. Run `search_job` or `search_jobs` again before using V2 to read saved
headers from an earlier version. Preserve the private `fifo` setting if your
workflow relies on chronological inference.
