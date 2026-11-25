# Setup and configuration

## 1. Choose where configuration lives

The installed application must work independently of the checkout. Use a private JSON file and pass its absolute path with `--config`.

Configuration-file precedence is: explicit `--config`, then `JOB_STATUS_CONFIG`, then the per-user `config.json`, then `job-status.json` in the working directory. An explicitly requested missing file is an error. Environment variables override values in the selected file.

The per-user location is `%LOCALAPPDATA%/job-status-mcp/config.json` on Windows, or `~/job-status-mcp/config.json` when `LOCALAPPDATA` is absent. The historical directory name is intentional: upgrades preserve existing tokens and state.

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
4. Configure **Google Auth Platform** branding and audience. For a personal account, use an external application in testing and add your own Google account under **Audience -> Test users**.
5. Configure data access for Gmail `gmail.readonly` and Sheets `drive.file`. They are requested through separate authorization flows.
6. Under **Clients**, create an OAuth client of type **Desktop app**. Download its JSON file to a private local directory.

The JSON filename is not a client ID or secret value: the program needs the full path to the downloaded file, including `.json`.

## 3. Authorize Gmail once

In PowerShell:

```powershell
$env:GOOGLE_CLIENT_SECRET = 'C:/private/client_secret.json'
Test-Path -LiteralPath $env:GOOGLE_CLIENT_SECRET -PathType Leaf
jobtracker --config C:/private/job-status.json auth
```

`Test-Path` must print `True`. Complete Google's browser flow and wait for `Authorization succeeded.` in the terminal. Gmail authorization permits programmatic mailbox reading; the server's catalog and candidate checks restrict what its tools expose. It cannot send, delete or edit mail.

On macOS/Linux, set the variable with `export GOOGLE_CLIENT_SECRET='/private/client_secret.json'`. Paths and shell syntax differ; commands and OAuth behavior are the same.

## 4. Authorize the Google Sheet once

Skip this step for Excel.

```powershell
jobtracker --config C:/private/job-status.json sheets-auth
jobtracker --config C:/private/job-status.json sheets-check
```

Use the account that owns or can edit the configured sheet. In the Google Picker flow, select that exact document. A different file ID is rejected. The application stores the Sheets token separately from the Gmail token; setup errors can retain pending approval so you can fix headers without repeating consent.

A successful `sheets-check` reports the configured document and numeric main-sheet ID without changing cells. Never paste tokens or downloaded OAuth JSON contents into a chat or issue.

If you use a separate desktop client for Sheets, set `GOOGLE_SHEETS_CLIENT_SECRET`; otherwise it falls back to `GOOGLE_CLIENT_SECRET`.

## 5. Verify on a disposable copy

```powershell
jobtracker --config C:/private/job-status.json sheets-verify
```

This command creates a Google Drive copy, tests changes there and compares the source before and after. It retains the copy and local report for inspection. It verifies literal text, stage creation/removal, idempotent writes and existing presentation. It does not authorize migration of an Excel file into your document.

## 6. Register the MCP server

Your MCP client launches a child process and exchanges messages over stdio. This is not a publicly hosted endpoint. Configure `jobtracker` as the executable and these separate arguments:

```text
--config
C:/private/job-status.json
serve
--api-version
v2
```

Use the executable's full path if the client does not inherit your terminal PATH. A checkout can instead use `uv` with the argument list shown in the README. Restart the MCP connection after changing the executable, arguments or API version. V2 exposes 15 tools; v1 exposes 14.

If you use Codex, register these executable/argument values through its MCP configuration. Project-scoped registration limits availability to that project; client tool-approval settings are separate from server-side validation.

## 7. Later sessions

Keep the config and state paths the same. Valid stored tokens do not need the OAuth client JSON at every launch. If Google expires or revokes consent, repeat the relevant authorization command. Testing-mode OAuth applications may require periodic reauthorization depending on Google's consent policy.

The optional local review UI is available through `jobtracker --config C:/private/job-status.json review`. It uses loopback and an access key and must use the same configuration as the server.

## Settings reference

| Environment variable | JSON key | Default / purpose |
| --- | --- | --- |
| `JOB_STATUS_CONFIG` | — | Explicit configuration file |
| `JOB_STATUS_BACKEND` | `backend` | `xlsx` or `sheets` |
| `JOB_STATUS_SPREADSHEET_ID` | `spreadsheet_id` | Fixed Sheets document ID |
| `JOB_STATUS_WORKBOOK` | `workbook` | `1- Job search.xlsx` in the working directory |
| `JOB_STATUS_STATE` | `state` | Per-source local state directory |
| `JOB_STATUS_AUTH` | `auth` | Shared local `auth` directory |
| `JOB_STATUS_LOG` | `log` | State directory's `logs` subdirectory |
| `JOB_STATUS_START_DATE` | `start_date` | Empty means the full scoped email history |
| `GOOGLE_CLIENT_SECRET` | — | Path to Gmail OAuth desktop JSON |
| `GOOGLE_SHEETS_CLIENT_SECRET` | — | Optional separate Sheets OAuth JSON |
| `JOB_STATUS_REVIEW_PORT` | — | Local review port, default `8765` |

Default state is partitioned by the hash of the Sheets ID or Excel path. Do not reuse another source's state directory to bypass that separation. Environment variables set in one terminal are not automatically inherited by an already-running MCP client.
