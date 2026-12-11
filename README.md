<p align="center">
  <img src="docs/assets/jobmailgate-banner.png" alt="JobMailGate MCP: email context scoped to your job catalog" width="100%">
</p>

<p align="center">
  <strong>Give your agent the email context it needs to track job applications, through searches scoped to your job catalog.</strong>
</p>

<p align="center">
  <a href="https://github.com/madics/jobmailgate-mcp/actions/workflows/checks.yml"><img src="https://github.com/madics/jobmailgate-mcp/actions/workflows/checks.yml/badge.svg?branch=main" alt="CI checks"></a>
  <a href="pyproject.toml"><img src="https://img.shields.io/badge/Python-3.13%20%7C%203.14-22d3ee?style=flat-square&amp;labelColor=0b1220" alt="Python 3.13 and 3.14"></a>
  <a href="docs/tools.md"><img src="https://img.shields.io/badge/JobMailGate_API-v2-a3e635?style=flat-square&amp;labelColor=0b1220" alt="JobMailGate API v2"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-22d3ee?style=flat-square&amp;labelColor=0b1220" alt="MIT license"></a>
</p>

<p align="center">
  <a href="#why-jobmailgate">Why JobMailGate</a> &middot;
  <a href="#how-it-works">How it works</a> &middot;
  <a href="#quick-start">Quick start</a> &middot;
  <a href="#documentation">Documentation</a> &middot;
  <a href="CONTRIBUTING.md">Contribute</a>
</p>

---

## Why JobMailGate

Your job search lives across a spreadsheet and recruitment emails. JobMailGate gives your coding agent a focused interface to connect them: discover correspondence, separate application attempts, and record statuses, dates, and interview stages with sources.

**Your catalog sets the search scope. Your agent interprets the evidence. JobMailGate validates the writes.**

<table>
<tr>
<td width="50%" valign="top">
<h3>Search with boundaries</h3>
<p>The agent chooses jobs from your catalog. The server generates Gmail header queries and checks which message IDs can be read.</p>
</td>
<td width="50%" valign="top">
<h3>Keep every application distinct</h3>
<p>Track separate attempts for the same role, application dates, numbered selection phases, and the source messages behind each update.</p>
</td>
</tr>
<tr>
<td width="50%" valign="top">
<h3>Update the table you use</h3>
<p>Use Google Sheets or Excel. Targeted writes preserve formatting, check for conflicting edits, and journal uncertain outcomes for recovery.</p>
</td>
<td width="50%" valign="top">
<h3>Pick up where you left off</h3>
<p>Saved runs distinguish reading from completed analysis. Reuse cached messages, resume unfinished work, and inspect execution traces.</p>
</td>
</tr>
</table>

## How it works

```mermaid
flowchart LR
    Catalog["Job catalog<br/>Google Sheets / Excel"] -->|Search scope| Gate["JobMailGate MCP"]
    Agent["Your coding agent"] <-->|MCP tools| Gate
    Gate <-->|Headers and scoped reads| Gmail["Gmail<br/>read-only"]
    Gate -->|Validated updates| Catalog
    classDef source fill:#0b1220,stroke:#64748b,color:#f1f5f9
    classDef gateway fill:#10313b,stroke:#22d3ee,color:#f1f5f9,stroke-width:2px
    class Catalog,Agent,Gmail source
    class Gate gateway
```

1. **Select jobs** from the current catalog and discover candidate headers.
2. **Read selected candidates** and connect messages to the correct role and application attempt.
3. **Prepare decisions** with dates, sources, notes, and selection phases. Apply any proposals returned for changes to the catalog.
4. **Check the outcome.** The server verifies the saved facts before completing analysis, so the next run can focus on unfinished work.

JobMailGate runs locally as a stdio MCP server. Your MCP client supplies the agent. The server does not call a language model or schedule periodic updates.

## Quick start

You need **Python 3.13 or 3.14**, [uv](https://docs.astral.sh/uv/getting-started/installation/), and an MCP client that can launch a local stdio server.

### 1. Install

These commands install the JobMailGate 0.4.0 development branch.

```sh
git clone --branch feat/mcp-workflow-improvements --single-branch https://github.com/madics/jobmailgate-mcp.git
cd jobmailgate-mcp
uv tool install . --python 3.13
jobmailgate --help
```

If the command is not on your PATH, run `uv tool update-shell` and reopen your terminal.

### 2. Connect Gmail and your catalog

Google requires a one-time OAuth setup using your own Cloud project. Gmail uses read-only access; Google Sheets has a separate token and a fixed document selection. Excel remains available as a local backend.

**Follow the [complete setup guide](docs/setup.md)** for configuration, API enablement, authorization, and a disposable-copy verification. The guide explains each Google step before you run it.

After setup, run `jobmailgate --config C:/private/jobmailgate.json doctor` with your own configuration path. The local check covers the configured document, database and token files. Run it with `--online` after authorization if you also want to verify access to Gmail and, for the Sheets backend, the configured spreadsheet.

### 3. Add the server to your MCP client

After setup, use this executable and argument sequence in your client's MCP configuration:

```text
jobmailgate --config C:/private/jobmailgate.json serve --api-version v2
```

Use an absolute path to your private configuration file and adapt the path to your system. Client configuration formats differ; see [MCP registration](docs/setup.md#6-register-the-mcp-server).

Ask your agent to confirm the connection before your first search:

> Call `get_workspace_status` and tell me which backend and document it reports.

Compare `source.backend` and `source.document` with your configuration. Expect `xlsx` and your workbook filename, or `sheets` and your spreadsheet ID. A fresh workspace has no saved search, analysis or write history yet.

<details>
<summary>Launching from a checkout or upgrading an existing setup</summary>

From a checkout, every command also works as `uv run python -m jobmailgate`. A client can launch it with:

```text
uv run --project C:/tools/jobmailgate-mcp python -m jobmailgate --config C:/private/jobmailgate.json serve --api-version v2
```

Existing `jobtracker` launchers, `server.py`, `JOB_STATUS_*` variables, and `job-status.json` files remain supported. Existing authentication and state directories are reused. The JobMailGate API v1 compatibility interface is available with `serve --api-version v1`.

Read [migration and recovery](docs/migration.md) before upgrading a live installation.

</details>

## Try it with your agent

> Use JobMailGate to check for updates to the job titled `Example job title`. Review the candidate headers and read the messages you need to establish what happened. You may apply verified updates for this job, with source messages for application dates, statuses and interview stages. Save new evidence even when the status is unchanged. Apply age-based rejection only if I explicitly request it.

Replace `Example job title` with a title in your catalog. If more than one job matches, identify the intended listing by company before searching.

The first automatic search establishes a baseline for that job. Later searches use the checkpoint to look for new messages and include previously discovered candidates with unfinished analysis.

Validated writes apply without a second confirmation dialog. The optional local review UI is available for inspection and manual corrections.

<details>
<summary>The tool sequence behind that request</summary>

```text
list_jobs -> start_search -> get_run_status -> get_review_batch
```

Pass the job ID from `list_jobs` to `start_search`. For a group, pass exact `include_statuses` or `exclude_statuses` when the request limits which jobs to check. The server applies these filters before it contacts Gmail. Keep the returned `run_id` and use `get_run_status` to see when discovery completes.

Page `get_review_batch` with its `next_cursor`. If discovery succeeds and there are no candidates to process, stop. Otherwise, use `read_candidate_messages` for relevant bodies and submit decisions with `prepare_analysis_batch`. Preparation saves work locally. Call `apply_changes` for proposal IDs returned by successful preparation. Report confirmed writes from the individual apply results and identify any unfinished work.

For recovery without Gmail calls, use `search_jobs(mode="cached")` and `read_candidate_messages(cache_only=true)`. Missing cached bodies fail explicitly.

See the [full batch example](docs/tools.md#batch-review-workflow) and the [individual tool contracts](docs/tools.md#versions) for arguments, limits and advanced operations.

</details>

## Access and privacy

> [!IMPORTANT]
> The server generates searches from your job catalog and checks access to message IDs. Company matches and previously linked conversations can still include unrelated correspondence. The agent must assess each candidate's relevance.

Gmail authorization gives the program mailbox reading capability. The MCP tools enforce the catalog and message scope; they do not provide OS isolation from an agent with independent filesystem access. Local state and audit logs can contain complete emails.

Read [architecture and trust boundaries](docs/architecture.md#security-and-local-data) for authorization, local storage, and data retention. Keep personal configuration, credentials, spreadsheets, databases, and logs out of Git.

## Documentation

| Guide | Start here when you want to... |
| --- | --- |
| [Setup and configuration](docs/setup.md) | Install, configure, authorize, and connect a client |
| [MCP tools](docs/tools.md) | Inspect tool arguments, results, and workflow contracts |
| [Architecture](docs/architecture.md) | Understand the layers, access boundaries, and persistence |
| [Migration and recovery](docs/migration.md) | Upgrade safely or reconcile an uncertain write |
| [Troubleshooting](docs/troubleshooting.md) | Diagnose setup and runtime problems |
| [Contributing](CONTRIBUTING.md) | Follow a request through the code and develop offline |
| [Changelog](CHANGELOG.md) | See what changed between versions |

## Contributing

Created and maintained by [Sergej Madić](https://github.com/madics). Thanks to everyone who contributes; see the [project contributors](https://github.com/madics/jobmailgate-mcp/graphs/contributors) and [commit history](https://github.com/madics/jobmailgate-mcp/commits/main/).

Contributions are welcome. Start with the [contributor guide](CONTRIBUTING.md): it explains code ownership, shared fixtures, and the path from an MCP request to a table update.

<details>
<summary>Run the development checks</summary>

```sh
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run coverage run -m unittest discover -s tests
uv run coverage report
uv run python scripts/check_repository.py
uv build --no-build-isolation
```

Offline tests use synthetic accounts and fake providers. Live Sheets verification is opt-in: `jobmailgate sheets-verify` creates a separate copy and checks that the source is unchanged.

</details>

---

<p align="center">
  <img src="docs/assets/jobmailgate-mark.svg" width="52" alt="JobMailGate logo"><br>
  <strong>JobMailGate MCP</strong><br>
  Open source under the <a href="LICENSE">MIT license</a>.
</p>
