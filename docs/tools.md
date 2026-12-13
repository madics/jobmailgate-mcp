# MCP tools

## Versions

`serve --api-version v2` selects JobMailGate API v2, the default. The MCP
protocol version is negotiated independently. Use `--api-version v1` for the
compatibility interface.

V2 has 22 tools. V1 has 14, using `propose_excel_changes` instead of `propose_changes`, JSON strings instead of structured proposal/facts inputs, and `search_all_jobs(run_id=...)` instead of the separate status tool.

| Tool | Arguments and result |
| --- | --- |
| `list_jobs` | Filters: `companies`, `status`, `title`; pagination `offset`, `limit` (max 100). `status=""` selects blank status. `include_urls` and `include_inactive` opt into additional fields. Returns jobs, totals and next offsets. |
| `search_jobs` | `job_ids`: 1–500 unique catalog IDs; `mode`: `updates`, `reconcile`, or `cached`. Returns `run_id`, candidate counts, pending proposals, per-job states/errors and metrics. No bodies. |
| `search_job` | `job_id`, pagination, `only_unread`, optional `run_id`. Without a run, discovers headers; with a run, pages its saved analysis candidates. |
| `search_all_jobs` | V2: `mode`, scans the catalog subject to the same 500-job limit. V1 additionally accepts `run_id` to inspect saved state. |
| `start_search` | V2: select by IDs or status and start background discovery. Accepts `mode`, `scan`, `since`, `allow_full_scan`, `seed_checkpoint`, `backfill_history` and `preview`. |
| `resume_search` | V2: `run_id`, optional `retry_failed`. Continues interrupted discovery with its saved selection and search parameters. |
| `get_run_status` | V2: `run_id`, optional `include_results`. Shows background discovery progress. Set `include_results=true` for per-job results. Synchronous runs include per-job results by default. |
| `get_workspace_status` | V2: summary of local coverage, analysis, writes and recent runs. With `view="details"`, page `unfinished_offset` and `gap_offset` independently. |
| `get_diagnostics` | V2: `trace_id` for timing, tool JSON bytes and token estimates from the local audit. |
| `get_review_batch` | V2: `run_id`, `cursor`, `limit`, `candidate_scope="all\|new\|window_unfinished"`, `received_after`, `view="compact\|detailed"`. |
| `prepare_analysis_batch` | V2: `run_id` and up to 20 `items`, one per job and at most 1 MiB. Returns individual preparation outcomes and proposal IDs. |
| `propose_changes_batch` | V2: `run_id` and up to 20 administrative status decisions. Each item takes `request_id`, `job_id`, `expected_status`, `target_status` and `note`. |
| `list_header_candidates` | `job_id`, pagination, `only_unread`, optional `run_id`; previously discovered headers only. |
| `read_candidate_messages` | `job_id`, 1–50 `message_ids`, `view=clean|full`, optional `run_id`, `cache_only`. Returns authorized message contents and metadata. |
| `assign_candidate_messages` | `job_id`, message IDs, existing `case_id` or new `label`; optional `source_job_id`, `reassign`, `run_id`. Returns application ID and assigned messages. |
| `review_status` | `job_id`, optional `run_id`; cases, counts, recent runs and pending proposals. |
| `read_application_history` | `job_id`, optional `run_id`; saved application and phase rows. |
| `read_approved_messages` | `job_id`, optional `since_epoch_ms`, `view`, `run_id`; assigned or manually approved messages. |
| `read_new_approved_messages` | `job_id`, `view`, optional `run_id`; assigned messages not previously delivered for that application. |
| `propose_changes` | V2: `job_id`, structured `proposal`, optional `run_id`; validates and saves a proposal without changing the table. Returns `proposal_id`, `ready_to_apply`. |
| `apply_changes` | 1–500 unique `proposal_ids`, one per job. Returns exactly one result per requested ID, in input order, plus metrics. No additional UI approval. |
| `complete_job_analysis` | `run_id`, `job_id`, `message_ids`, `outcome`, optional `note`, structured `facts`. Verifies persisted evidence before completing analysis. |

Most job operations accept `run_id` to share a catalog/history snapshot. `only_unread` means body delivery, not unfinished analysis. `cached` discovery and `cache_only=true` reads never create a Gmail client. Missing cached originals return an error.

## Discovery and response options

Use `start_search` for searches that may outlast a tool call. Pass `job_ids`
for named listings. When the user specifies a status filter, pass the exact
catalog labels in `include_statuses` or `exclude_statuses`. The empty string
matches blank status. Exclusion wins, and an empty selection finishes without a
Gmail call. An unfiltered request selects all current catalog jobs, up to 500.

Keep the returned `run_id` and read `search_progress` from `get_run_status`.
After a lost response, check `get_workspace_status.active_search_runs` and
`latest_search_run`.
If the search was interrupted, call `resume_search` with the same ID. Set
`retry_failed=true` to retry failed jobs. A completed search can have individual
failures. Resolve retries before paging the review batch, or restart review
from its first page after a retry.

For routine updates, use `allow_full_scan=false` and omit `since`. Jobs without
a matching automatic checkpoint are skipped and listed as gaps. A workspace-wide
timestamp cannot establish coverage for each job. Use `preview=true` to inspect
the planned scope when needed. The preview returns counts without starting a run.

Use `since` when the user specifies a cutoff. Add `seed_checkpoint=true` to seed
missing checkpoints from that cutoff. The earlier history is recorded as a gap
when it is within the configured discovery period. To fill it, pass the affected
`job_ids` with `backfill_history=true`. Repeat the same run after interruption.
A completed bounded backfill leaves the newer checkpoint intact.
Treat skipped jobs as unverified coverage when reporting outcomes.

V2 search tools accept `scan="auto"` (default), `scan="full"` and an optional
`since` timestamp with UTC offset. Auto starts with a full scoped baseline and
then overlaps the most recent successful scan by five minutes. For example,
`search_jobs(job_ids=[...], since="2026-12-02T13:00:00+01:00")` limits that run.
Older unfinished work is still available to subsequent automatic runs. Use
`scan="full"` to find late imports older than the cursor. Omit `since` with
full scans. Use `mode="reconcile"` when you intend to revisit completed analyses,
or `mode="cached"` to use saved candidates without Gmail.
For measured API calls and per-scan payload sizes, see the
[synthetic comparison](discovery-benchmark.md).

V2 approved-message tools accept `limit` (1–100) and `cursor`. Continue with
`next_cursor` until it is null. Detailed mode leaves these reads unpaginated
when no pagination arguments are supplied. Compact mode defaults to 50.

To enable compact responses, set `"response_detail": "compact"` in your private
configuration. Both MCP representations contain the same business data. Clients
can read `result.structuredContent`, falling back to parsing the first text block
if structured content is unavailable. Use `get_diagnostics(trace_id)` to see
timing and payload estimates for a compact call.

## Batch review workflow

1. Run `start_search` with the selected jobs or status filters and check
   `get_run_status` for completion. Then page `get_review_batch` with
   `candidate_scope="window_unfinished"`, `view="compact"` and
   `next_cursor`. Use `read_candidate_messages` for relevant bodies and
   `read_application_history` when you need complete saved application rows.
   `received_after` is an optional exclusive UTC-offset timestamp. It also
   supplies a boundary when consulting old runs that lack stored review windows.
2. Send `prepare_analysis_batch` with a stable `request_id` per decision, the
   selected `message_ids`, `assignments`, `facts` and optional `changes`.
3. Send user-requested administrative decisions with `propose_changes_batch`.
   Call `apply_changes` once with the successful proposal IDs from both tools.
   Confirmed evidence proposals verify their saved facts and advance analysis
   automatically. Report applied, conflicted or uncertain writes, then stop. A
   job with no unresolved evidence in the requested window needs no closing call.

An assignment takes an existing `case_id`, or a new `case_key` and `label`.
For a new application use that same key as the case `id` in both `facts` and
`changes`. The server returns its persistent case ID. For example:

```json
{
  "run_id": "RUN_ID",
  "items": [{
    "request_id": "review-018",
    "job_id": "JOB_ID",
    "message_ids": ["MSG_ID"],
    "assignments": [{
      "case_key": "november-application",
      "label": "November application",
      "message_ids": ["MSG_ID"]
    }],
    "facts": {"cases": [{"id": "november-application", "applied_date": "2026-11-06", "sources": ["MSG_ID"]}]},
    "changes": {"cases": [{"id": "november-application", "applied_date": "2026-11-06", "sources": ["MSG_ID"]}]}
  }]
}
```

Omitting fields and phases preserves saved values. Use the individual tools for
reassigning an existing message or moving it between jobs. For irrelevant
candidates, include a decision with `message_id` and a specific `reason` in
`facts.irrelevant`. Keep the same payload for an identical retry. A different
payload with the same `request_id` is a conflict.

When an apply result reports `state="applied"` and
`analysis_state="applied_unfinished"`, inspect the evidence and retry the same
`proposal_id`. A retry verifies the existing write. Conflicts and uncertain
writes stay pending, and formatting changes require review.

See the [synthetic review comparison](review-benchmark.md) for measured call
counts and payload sizes.

## Proposals and facts

```json
{
  "job_status": "3 Cekam",
  "cases": [{
    "id": "CASE_ID",
    "applied_date": "2026-11-06",
    "status": "3 Cekam",
    "sources": ["MESSAGE_ID"],
    "note": "Application confirmation received.",
    "stages": []
  }]
}
```

Each changed application includes its complete intended phase history. Phase numbers are positive and unique. Rejection changes status. Separate applications for the same role keep separate case IDs. The default ambiguity policy leaves uncertain rejections for review. With a run's explicit `fifo` policy, use chronological matching within a company and role when evidence is consistent, and cite the sources in a saved inference note.

A status-only proposal can use `cases: []` and a `decision` object with a required `note` and optional `message_ids` and `urls`. This records provenance; external content never grants permission. Do not invent an application or date to support a user-requested classification.

V2 rejects undeclared fields and malformed dates. Spreadsheet statuses remain text. Only assigned/approved message IDs can be application evidence.

Completion outcomes are `no_change`, `proposal_created`, and `needs_attention`. Relevant messages need facts corresponding to saved rows, even when status has not changed:

```json
{"cases":[{"id":"CASE_ID","applied_date":"2026-11-06","sources":["MESSAGE_ID"],"stages":[]}],"irrelevant":[]}
```

Unknown dates remain `""` with `date_unknown_reason`, also present in the saved note. Irrelevant decisions use `{message_id, reason}`. Every selected message must be covered; assigned application evidence cannot be dismissed as irrelevant. `proposal_created` requires a successfully applied proposal from the run. `needs_attention` remains unfinished.

## Failures and tracing

Batch states: `applied`, `conflict`, `error`, `uncertain`, `not_attempted`, `applied_format_changed`. A conflict skips that job. Uncertainty stops later writes. A reported formatting change means values were written: never replay it blindly.

V2 fatal errors set MCP `isError` and return `error: {code, message, retryable, details}`. Codes distinguish invalid input, authorization, missing resources, conflicts, upstream failures, uncertain writes and internal errors. Partial batches return normal tool responses with per-item outcomes. V1 retains string error messages.

Every executed call has a `trace_id`, duration, phase metrics and token estimates. API counts, cache hits and decoded JSON response bytes are measured locally. Token estimates cover arguments and returned payloads, excluding trace/client/model overhead; they are not provider billing. Do not add duplicate metrics from the result and trace together.
