# Setup and configuration

## 1. Choose where configuration lives

The installed application must work independently of the checkout. Use a private JSON file and pass its absolute path with `--config`.

Configuration-file precedence is: explicit `--config`, then `JOBMAILGATE_CONFIG` (with `JOB_STATUS_CONFIG` as a fallback), then the new per-user `config.json`, then the legacy per-user `config.json`, then checkout-local `jobmailgate.json`, then legacy `job-status.json`. An explicitly requested missing file is an error. Environment variables override values in the selected file.

The new per-user location is `%LOCALAPPDATA%/jobmailgate-mcp/config.json` on Windows, or `~/jobmailgate-mcp/config.json` when `LOCALAPPDATA` is absent. The old `job-status-mcp/config.json` location is still read. Existing `job-status-mcp` data directories are reused for default state and authorization paths; new installations use `jobmailgate-mcp`. Explicit paths override those defaults. No tokens or databases are moved by the rename.

Use `jobmailgate.example.json` from the checkout as a starting point for your private configuration. Keep personal configuration outside Git.

For Google Sheets:

```json
{"backend":"sheets","spreadsheet_id":"YOUR_SPREADSHEET_ID"}
```

Get the ID from `https://docs.google.com/spreadsheets/d/YOUR_SPREADSHEET_ID/edit`. Use a native Google Sheets document; an Excel file merely stored in Drive is not equivalent. The account used in the browser must have edit access. The document does not need to be public or live in a special folder.

For Excel:

```json
{"backend":"xlsx","workbook":"C:/private/Job search.xlsx"}
```

The first sheet must begin with `Firma`, `Naslov oglasa ili rola`, a link column, and a status column, in that order. Managed history uses `Prijave` and `Faza N`; do not manually change their headers or duplicate IDs. Sheets setup validates the existing header aliases and pins the main sheet by numeric ID.

## 2. Create a Google Cloud project

This is required because the application uses your OAuth client rather than a shared hosted service. Use the same project for the OAuth client and enabled APIs.

1. Open [Google Cloud Console](https://console.cloud.google.com/) and create or select a project.
2. Under **APIs & Services -> Library**, enable **Gmail API**.
3. For Sheets, also enable **Google Drive API**, **Google Sheets API**, and **Google Picker API**.
4. Configure **Google Auth Platform** branding and audience. For a new OAuth application, use **JobMailGate MCP** as the display name. Existing OAuth clients and credentials continue to work with their existing display name. For a personal account, use an external application in testing and add your own Google account under **Audience -> Test users**.
5. Configure data access for Gmail `gmail.readonly` and Sheets `drive.file`. They are requested through separate authorization flows.
6. Under **Clients**, create an OAuth client of type **Desktop app**. Download its JSON file to a private local directory.

The JSON filename is not a client ID or secret value: the program needs the full path to the downloaded file, including `.json`.

## 3. Authorize Gmail once

In PowerShell:

```powershell
$env:GOOGLE_CLIENT_SECRET = 'C:/private/client_secret.json'
Test-Path -LiteralPath $env:GOOGLE_CLIENT_SECRET -PathType Leaf
jobmailgate --config C:/private/jobmailgate.json auth
```

`Test-Path` must print `True`. Complete Google's browser flow and wait for `Authorization succeeded.` in the terminal. Gmail authorization permits programmatic mailbox reading; the server's catalog and candidate checks restrict what its tools expose. It cannot send, delete or edit mail.

On macOS/Linux, set the variable with `export GOOGLE_CLIENT_SECRET='/private/client_secret.json'`. Paths and shell syntax differ; commands and OAuth behavior are the same.

## 4. Authorize the Google Sheet once

Skip this step for Excel.

```powershell
jobmailgate --config C:/private/jobmailgate.json sheets-auth
jobmailgate --config C:/private/jobmailgate.json sheets-check
```

Use the account that owns or can edit the configured sheet. In the Google Picker flow, select that exact document. A different file ID is rejected. The application stores the Sheets token separately from the Gmail token; setup errors can retain pending approval so you can fix headers without repeating consent.

A successful `sheets-check` reports the configured document and numeric main-sheet ID without changing cells. Never paste tokens or downloaded OAuth JSON contents into a chat or issue.

If you use a separate desktop client for Sheets, set `GOOGLE_SHEETS_CLIENT_SECRET`; otherwise it falls back to `GOOGLE_CLIENT_SECRET`.

## 5. Verify on a disposable copy

```powershell
jobmailgate --config C:/private/jobmailgate.json sheets-verify
```

This command creates a Google Drive copy, tests changes there and compares the source before and after. It retains the copy and local report for inspection. It verifies literal text, stage creation/removal, idempotent writes and existing presentation. It does not authorize migration of an Excel file into your document.

## 6. Register the MCP server

Before registration, check the same private configuration you will pass to the server:

```powershell
jobmailgate --config C:/private/jobmailgate.json doctor
```

This checks local configuration, document settings, the database and token files. A
new workspace may report `database: not_initialized` until it first uses local state.
After authorization, add `--online` after `doctor` to verify Gmail access and, for
the Sheets backend, access to the configured spreadsheet. The online check uses
stored authorization and performs read-only checks without opening an OAuth dialog.

Your MCP client launches a child process and exchanges messages over stdio. This is not a publicly hosted endpoint. Configure `jobmailgate` as the executable and these separate arguments:

```text
--config
C:/private/jobmailgate.json
serve
--api-version
v2
```

Use the executable's full path if the client does not inherit your terminal PATH. A checkout can instead use `uv` with the argument list shown in the README. Restart the MCP connection after changing the executable, arguments or API version. JobMailGate API v2 exposes 19 tools and v1 exposes 14.

If you use Codex, register these executable/argument values through its MCP configuration. Project-scoped registration limits availability to that project; client tool-approval settings are separate from server-side validation.

Ask the agent to call `get_workspace_status` and report `source.backend` and
`source.document`. Compare these with your chosen backend and workbook filename
or spreadsheet ID. A fresh workspace has no saved search, analysis or write history.
This status tool reads local state. Use the online doctor check above to verify
Google access.

## 7. Later sessions

Keep the config and state paths the same. Valid stored tokens do not need the OAuth client JSON at every launch. If Google expires or revokes consent, repeat the relevant authorization command. Testing-mode OAuth applications may require periodic reauthorization depending on Google's consent policy.

The optional local review UI is available through `jobmailgate --config C:/private/jobmailgate.json review`. It uses loopback and an access key and must use the same configuration as the server.

## Settings reference

| Environment variable | JSON key | Default / purpose |
| --- | --- | --- |
| `JOBMAILGATE_CONFIG` | — | Explicit configuration file |
| `JOBMAILGATE_BACKEND` | `backend` | `xlsx` or `sheets` |
| `JOBMAILGATE_SPREADSHEET_ID` | `spreadsheet_id` | Fixed Sheets document ID |
| `JOBMAILGATE_WORKBOOK` | `workbook` | `1- Job search.xlsx` in the working directory |
| `JOBMAILGATE_STATE` | `state` | Per-source local state directory |
| `JOBMAILGATE_AUTH` | `auth` | Shared local `auth` directory |
| `JOBMAILGATE_LOG` | `log` | State directory's `logs` subdirectory |
| `JOBMAILGATE_START_DATE` | `start_date` | UTC start of day for a full scoped scan. Empty covers the scoped history. |
| `JOBMAILGATE_RESPONSE_DETAIL` | `response_detail` | `detailed`. Use `compact` for V2 replies with a trace ID and a 50-message default page for approved reads. |
| `JOBMAILGATE_AMBIGUOUS_REJECTION_POLICY` | `ambiguous_rejection_policy` | `needs_attention`. Set `fifo` explicitly to use chronological matching as an inference. |
| `GOOGLE_CLIENT_SECRET` | — | Path to Gmail OAuth desktop JSON |
| `GOOGLE_SHEETS_CLIENT_SECRET` | — | Optional separate Sheets OAuth JSON |
| `JOBMAILGATE_REVIEW_PORT` | — | Local review port, default `8765` |

Default state is partitioned by the hash of the Sheets ID or Excel path. Do not reuse another source's state directory to bypass that separation. Environment variables set in one terminal are not automatically inherited by an already-running MCP client.

All `JOB_STATUS_*` variables remain supported as legacy aliases. When both forms are set, `JOBMAILGATE_*` takes precedence for the same setting. The Google credential variable names are unchanged. `jobtracker` and `python -m jobtracker` remain compatibility launchers; new setups should use `jobmailgate` or `python -m jobmailgate`.
