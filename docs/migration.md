# Upgrading to 0.2 and recovering failures

## Before upgrading

1. Stop old MCP and review processes so two application versions do not use the same state concurrently.
2. Back up your current state, log and authentication directories. Keep the existing configuration and source identity.
3. Install the new checkout. Decide whether the client should use default v2 or explicit `serve --api-version v1`.
4. For a dry run, copy your database using SQLite's backup API into a separate directory and set `JOB_STATUS_STATE` to that copy. Do not copy a live database file without its WAL context using a plain filesystem copy.
5. Run the offline checks and `sheets-verify` against a disposable copy before using the upgraded server for production changes.

## Automatic database upgrade

Startup detects an unversioned 0.1 database and adopts it without resetting IDs, cases, assignments, receipts, proposals or journals. Existing state is backed up into `STATE/database-backups/schema-VERSION-UNIQUE.sqlite3` before a schema change. Migration steps and schema-version updates run transactionally. A failure rolls back, retains the backup and stops startup. Newer unsupported schemas are refused.

Schema version 2 makes account identity part of analysis-result identity and adds query indexes. Existing rows with unknown accounts are retained without being trusted as current-account completion. Tokens and spreadsheet contents are not migrated.

An old pending proposal is never automatically applied or rewritten. V1/v2 transport selection does not bypass legacy fingerprint or recovery checks.

## Client changes

V2 renames `propose_excel_changes` to `propose_changes`; pass a `proposal` object instead of `proposal_json`. Completion uses a `facts` object instead of `facts_json`. Query saved runs through `get_run_status(run_id)` rather than `search_all_jobs(run_id=...)`. Structured errors replace fatal string errors. All current tool details are in [tools](tools.md).

V1 remains available throughout 0.2.x. Restart the MCP process after changing its API-version argument. Removal of v1 is a future breaking release, not part of 0.2.

## Uncertain writes

Do not retry by constructing new proposals. Inspect the returned proposal/batch IDs and trace, then let the recovery path compare the recorded plan against the document. Already-applied writes are acknowledged without replay. An unresolved plan blocks further writes. `applied_format_changed` means values were saved and presentation needs inspection.

For an interrupted analysis, inspect the saved run and pending proposals, then resume the run or recover discovered candidates with cached mode. Reading a message alone never marks its facts as saved.

**Never restore an older database over newer successful writes.** First stop processes, preserve both states, inspect the destination and journals, and reconcile the actual outcome. A database backup is not an automatic undo operation for Google Sheets.
