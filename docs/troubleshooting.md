# Troubleshooting

| Symptom | Action |
| --- | --- |
| `jobmailgate` not found | Run `uv tool update-shell`, reopen the terminal, or use `uv run python -m jobmailgate` from the checkout. |
| OAuth JSON not found | Supply the full filename including `.json`; PowerShell `Test-Path -LiteralPath $env:GOOGLE_CLIENT_SECRET -PathType Leaf` must return `True`. |
| Google 403: application testing | Add the signing-in account under Google Auth Platform -> Audience -> Test users in the OAuth client's project. |
| API disabled | Enable Gmail API, and for Sheets also Drive API, Sheets API and Picker API, in that same project. |
| Empty Picker | Confirm the Google account, document ID, native Sheets format and edit access. The Drive folder is not the access criterion. |
| Wrong file rejected | Keep the configured ID and choose that exact document; do not broaden Drive permissions as a workaround. |
| Authorization expired/revoked | Repeat `auth` or `sheets-auth` for the relevant separate token. Never paste token contents into an issue. |
| Headers rejected | Restore the documented job/managed headers; renaming the main sheet is supported through its numeric ID, changing its structure is not. |
| Tool name/argument mismatch | Check `serve --api-version`; 0.2 defaults to v2. Old clients can explicitly use v1. |
| Cached body missing | Cached-only mode deliberately does not fetch Gmail. Start a normal scoped read only if email access is intended. |
| Database newer than application | Install a compatible application; do not reset `user_version` or delete the database. |
| Uncertain write | Stop subsequent writes and follow [recovery](migration.md). Do not blindly replay or restore an old database. |
| Review port busy | Stop the previous review process or set `JOB_STATUS_REVIEW_PORT` to another local port. |

For a public issue include the application/Python version, backend, API version, redacted error code and trace ID, reproduction steps and synthetic fixtures. Exclude email bodies, spreadsheets, tokens, OAuth JSON, database backups and private URLs.
