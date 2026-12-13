# Commit-based implementation roadmap

## Fixed decisions

Two releases: 0.3.0 discovery/contracts/diagnostics; 0.4.0 batch review.
V1 remains supported; V2 changes are additive except its documented incremental
discovery default. Detailed output remains default; compact is opt-in.
No periodic full scan, scheduler, mailbox-wide synchronization, server-side model
or Excel-to-Sheets migration is part of this work.

Discovery: V2 search_job/search_jobs/search_all_jobs accept `since` (ISO timestamp
with offset) and `scan=auto|full`. Auto uses a successful per-job checkpoint with
five-minute overlap; jobs without a trustworthy checkpoint get one full scoped
baseline. Keys include source, authorization, job and query fingerprint. Advance
to scan start only after all pages/threads succeed and results are committed.
Preserve unfinished candidates, serialize same-job discovery and deduplicate IDs.
Explicit since excludes older work from that run but retains it; it overrides
configured lower bounds and never advances automatic checkpoints. Since+full and
changing an existing run's bounds are invalid. Cached mode stays offline, supports
since filtering and rejects full. Reconcile without since requests full discovery
and reanalysis; updates+full refreshes discovery without reanalyzing completed work.
Initial full scans respect start_date at UTC midnight. Use epoch seconds in Gmail
queries and exact internalDate filtering; record actual windows and candidate counts.
Later-imported old mail requires explicit full discovery.

Status: get_workspace_status reads configuration/local state without network I/O;
report source, last successful discovery and coverage, analysis, confirmed writes,
unfinished items and resume IDs. Unknown old timestamps remain unknown.
Diagnostics: get_diagnostics(trace_id), doctor and explicit doctor --online;
no interactive authorization, email bodies or credentials in diagnostics.
Compact responses keep business data, errors, continuations and trace_id; detailed
keeps the legacy trace. Preserve both MCP representations, normalize one in examples.
Approved-message pagination must not skip when delivery changes; compact default 50,
legacy detailed unpaginated calls retained. Shared instructions <=1,000 characters.
Public ambiguity default needs_attention; user can opt into FIFO. Freeze policy in runs.

Batch: get_review_batch(run_id,cursor,limit), default 50/max 100 headers with concise
context and no bodies. prepare_analysis_batch(run_id,items) accepts <=20 items/1 MiB,
one per job, stable request_id per item, selected messages, case assignments, facts,
changes and justified irrelevant decisions. Store facts once with analysis_id.
Identical retries reuse results; changed payload under the same key conflicts.
New case keys map stably to IDs. Merge supplied fields/phases, preserve omitted data.
Deletion/cross-job moves/reassignments remain explicit advanced operations.
Preparation is atomic per item, with no spreadsheet write. Existing apply_changes
finalizes linked analyses only after verifying confirmed writes. Applied-but-unfinished
is explicit; recovery never replays writes. Conflicts/uncertainty/formatting changes
do not auto-complete. No-change may finish in preparation after persisted-fact checks.

## Resume and validation

Read AGENTS, checkpoint, active step and targeted code only. Check Git before trusting
the checkpoint. Include updated checkpoint in each successful commit. Unfinished work
is recorded explicitly, not committed as falsely complete. Keep logs outside Git.
Run scripts/check_development.py before implementation commits; it runs lint, format
check, mypy, offline coverage, repository checks and build. Release gates additionally
run installed-wheel smoke tests for both launchers/API versions. No live writes except
an explicitly invoked disposable-copy verification. Measure API calls/metadata/bytes
and time on equivalent synthetic cold/warm workloads; do not claim provider usage.

## C00 — docs(dev): add implementation roadmap and resume checkpoints
Create AGENTS, this roadmap and compact development-state; record baseline checks.
Acceptance: a new session can identify C01 without this conversation.

## C01 — feat(mcp): expose precise input schemas and tool annotations
Enums, bounds, parameter descriptions, actual-effect annotations; preserve valid calls.
Acceptance: schema and runtime agree; V1/V2 work; state-changing reads are not read-only.

## C02 — fix(mcp): separate protocol errors from tool failures
Unknown tools use JSON-RPC errors, known invalid input uses structured execution errors.
Acceptance: real stdio tests; sanitize failures; never edit the installed SDK.

## C03 — feat(state): persist scoped discovery checkpoints
Versioned checkpoint/provenance storage and atomic repositories, with migration backup.
Acceptance: rollback, unknown legacy provenance, authorization/source isolation.

## C04 — feat(search): support explicit timestamp windows
V2 since/scan inputs, UTC/epoch conversion, exact filtering and cached filtering.
Acceptance: boundaries/timezones/invalid combinations; no automatic advancement yet.

## C05 — feat(search): resume discovery from successful checkpoints
Automatic baselines, overlap, unfinished retention, per-job serialization.
Acceptance: failed later pages/threads and concurrency cannot advance incorrectly;
no periodic full scans; completed analysis remains excluded.

## C06 — feat(status): expose workspace state and processing coverage
Workspace status and distinct discovery/analysis/write-confirmation timestamps.
Acceptance: no network calls; coverage and unknown old timestamps explicit.

## C07 — feat(diagnostics): add trace lookup and setup checks
Trace lookup, doctor, --online and correctly scoped token estimates.
Acceptance: offline is offline, online read-only, no credentials/content leaked.

## C08 — feat(output): add opt-in compact tool responses
Detailed default, compact business payload+trace_id; details stay in audit.
Acceptance: schemas/representations agree, all failure states visible.

## C09 — feat(mail): paginate approved message reads
Optional pagination, compact default 50, legacy detailed behavior retained.
Acceptance: delivery mutation cannot skip messages; only returned messages delivered.

## C10 — feat(policy): configure ambiguity handling and shorten instructions
Configurable FIFO, frozen run policy, short shared instructions and clarified names.
Acceptance: needs_attention default, explicit FIFO inference, instruction budget.

## C11a — fix(search): enforce authorization when reusing saved candidates
Close the release review gap where legacy header and read records could be reused
through V2 after an account change. Require scope on candidate access without
assigning unknown historical records to the current account.

## C11 — chore(release): validate and document version 0.3.0
Synthetic incremental/full comparisons, setup/migration examples, metadata and terminology.
Acceptance: full checks and isolated wheel smoke; record measured comparisons.

## C12 — feat(review): return paginated review context
Run-scoped get_review_batch, deterministic pagination, concise context, no bodies.
Acceptance: authorized scope, default/max limits, continuation and empty runs.

## C13 — feat(analysis): persist idempotent analysis plans
Durable plans, request identity, stable new-case mapping and merge contracts.
Acceptance: replay/conflict, omitted-field preservation, transactional storage.

## C14 — feat(analysis): prepare review decisions in batches
Prepare <=20 items/1 MiB, one per job, per-item atomicity, no external writes.
Acceptance: partial failure leaves no partial item; no-change verifies saved facts.

## C15 — feat(writes): finalize persisted analyses after confirmed writes
Link apply_changes to stored analysis verification/completion.
Acceptance: applied-but-unfinished, idempotent recovery, partial/uncertain outcomes.

## C16 — chore(release): validate and document version 0.4.0
Preferred workflow, end-to-end comparisons, metadata and complete checkpoint.
Acceptance: both backends/APIs/launchers, full checks, wheel smoke and recovery tests.

## C17 — docs(setup): install the documented 0.4.0 branch
Point the quick start to the 0.4.0 development branch and clarify API v1 availability.
Acceptance: clean clone of the named remote branch, isolated uv install and CLI help.

## C18 — docs(setup): verify the configured workspace before first use
Document local doctor checks and confirm the expected catalog through MCP after registration.
Acceptance: offline doctor and MCP workspace status agree with a synthetic catalog.

## C19 — docs(workflow): lead with the incremental batch review
Lead with a single job, automatic discovery and the batch workflow, including write authorization.
Acceptance: V2 tool schemas and synthetic empty, no-change and confirmed-write cases.

## C20 — feat(search): persist selection before discovery
Apply explicit status and ID filters to one catalog snapshot and save the bounded selection.
Acceptance: 126 of 411 selected, exact status semantics, empty scope without Gmail.

## C21 — feat(mcp): run discovery in the background and resume by ID
Expose start, progress and resume on API v2 with durable per-job outcomes.
Acceptance: responsive stdio, interruption recovery, targeted retry and authorization.

## C22 — perf(gmail): combine compatible targeted queries
Share identical results and combine clauses with the same authorized scope and time window.
Acceptance: equivalent candidate sets, pagination and API call measurements.

## C23 — docs(workflow): guide agents through scoped discovery
Document filtering, automatic checkpoints, MCP recovery and confirmed grouped writes.
Acceptance: full offline gate and verified API examples.

## C24 — docs(readme): use a static workflow diagram
Embed a repository SVG so the README can display the workflow as an image.
Acceptance: valid SVG, accessible image text, and passing repository checks.

## C25 — test(release): check background tools in the installed wheel
Update the isolated stdio smoke check for the V2 tool list.
Acceptance: both launchers expose the expected V1 and V2 tools in CI.

## C26 — feat(search): bound routine Gmail discovery and track history gaps
Add strict discovery, optional preview, explicit checkpoint seeding and targeted history backfill.

## C27 — feat(review): page compact unresolved evidence by search window
Review recent unresolved messages, including interrupted discovery, and page workspace backlog.

## C28 — feat(writes): prepare administrative status proposals in one batch
Use one Sheets snapshot and validate requests before reporting individual proposal outcomes.

## C29 — perf(sheets): verify single-status writes with targeted reads
Keep identity, conflict, presentation and recovery checks with narrower provider reads.

## C30 — test(workflow): measure and document the scoped workflow
Exercise the synthetic workload and both installed MCP interfaces.

## Rollout
Stop old servers, back up state, upgrade, restart MCP and inspect actual tool schemas.
Preserve private FIFO preference without committing private configuration. Do not
restore an old database over newer spreadsheet writes. Recheck source ownership.
