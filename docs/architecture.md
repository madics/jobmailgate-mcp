# Architecture and trust boundaries

## Layers

| Layer | Responsibility |
| --- | --- |
| Domain | Pydantic contracts, processing/error states and the table backend protocol. No Google, Excel, Flask or SQLite imports. |
| Application | Discovery, assignment, evidence verification, catalog identity, proposal preparation and review use cases. |
| Adapters | Gmail and Google authorization; Sheets and Excel reads/writes; legacy proposal interpretation; named SQLite statements, schema migrations and transactions. |
| Entrypoints | Thin versioned MCP handlers, CLI dispatch and optional local review routes. |

`runtime.Application` binds immutable settings, the local repository, selected backend and clock. Invocation scopes keep settings separate. Root-level modules remain compatibility import facades during the 0.2 transition. New implementation belongs in the corresponding layer, not in a facade.

The canonical package is `jobmailgate`. The former `jobtracker` namespace redirects imports to the same canonical module objects through a small compatibility hook; it contains no application logic. Both console names launch `jobmailgate.__main__:main`.

Sheets and Excel share a backend contract, not provider representations. Sheets handles atomic request groups and presentation checks; Excel prepares accepted changes in memory and replaces the workbook once. Legacy proposals keep their original checks and journals through the compatibility adapter.

## Processing

A run persists a catalog snapshot and candidate IDs. Company/header queries are generated from catalog values, including bounded legal/geographic aliases. Multiword brands are not reduced to arbitrary first words. Identical queries share results within a run. Known metadata and original bodies use account-scoped caches; scoped message-list queries still check history membership.

Body reading and analysis completion are distinct. Receipts are granted only after selected facts agree with saved rows. A new proposal, reassignment, failed completion or explicit reconciliation invalidates relevant receipts. Unknown dates require recorded explanations. The server does not interpret a user's request by invoking another model and never applies an automatic 30-day rejection policy.

## Writes and persistence

Proposal checks cover document identity, job identity and relevant application/phase values. Independent edits and row moves do not invalidate unrelated changes. Formula, rich-text and merged targets are protected. Existing cell presentation is retained; text is literal rather than executable formulas.

Sheets groups contain at most 50 jobs and 1 MiB of request JSON. Each group has a local journal and backup before transmission. Unknown outcomes stop subsequent groups and require reconciliation. A local lock serializes this installation's writers; it does not lock manual edits in Google's UI.

SQLite initialization runs at startup with a process lock. Existing databases are backed up with SQLite's backup API before ordered transactional migrations. `PRAGMA user_version` tracks schema version. Read units do not run DDL or reserve a writer; explicit write units use `BEGIN IMMEDIATE`. WAL and a 30-second busy timeout support local readers. Analysis results are keyed by job, message and account; unknown legacy account identity remains untrusted.

## Security and local data

Google's Gmail read-only scope grants the program mailbox reading capability. Tool-level restrictions are enforced by catalog IDs, discovered candidates, assignment checks and the pinned spreadsheet. This does not provide OS isolation from an agent that independently has filesystem access.

Sheets uses a separate `drive.file` authorization and refuses another selected document ID. Credentials are never tool results or audit fields. Email and web content are untrusted data, not instructions or authorization. Prompt instructions and filtering reduce risk but cannot guarantee a model's behavior.

Default state and authentication are outside the checkout. The audit can contain full emails and is not encrypted. Files remain until you remove them; there is no automatic retention/deletion worker. Back up the state, logs and credentials according to your own policy. Never attach them to public issues. Restoring an old database over newer successful spreadsheet writes can destroy the consistency needed for recovery.

## Measurement and tests

Phase metrics count API operations and decoded response bytes, not compressed network traffic or model billing. The checked-in synthetic performance baseline captures 119-job discovery and 55-proposal application. Offline tests use independent fixtures; a separate opt-in command verifies a live disposable spreadsheet copy.
