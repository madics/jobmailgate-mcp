# Changelog

## 0.4.0

- Page a run's authorized headers and application context with `get_review_batch`.
- Prepare multiple jobs with `prepare_analysis_batch`. Each successful item has
  durable facts, stable request and application identifiers, and a proposal when
  the document needs changes.
- Verify linked analyses after applying proposals. Retrying a confirmed write
  resumes facts verification without resending the write.

## 0.3.0

- Add incremental Gmail discovery and explicit UTC windows to JobMailGate API v2.
- Use source and authorization provenance for candidate access and successful scans.
- Add local workspace status, trace diagnostics and the `doctor` command.
- Support optional compact responses and cursor pagination for approved messages.
- Save the configured ambiguity policy in each run and reduce shared MCP instructions.

## 0.2.0

- Rename the project to JobMailGate MCP, publish checkout artifacts as `jobmailgate-mcp`, and use `jobmailgate` for the Python package, CLI, MCP server identity and local UI. Retain legacy launchers, imports, settings and existing state/authentication locations.
- Add structured MCP v2 proposals/facts and a separate run-status tool; retain explicit v1 mode for 0.2.x.
- Fix missing/misclassified results after uncertain legacy writes and preserve batch input order.
- Separate application workflows, provider writers, persistence statements and thin entrypoints.
- Add immutable settings, application scopes, shared backend contracts and independent test fixtures.
- Introduce backed-up, transactional SQLite migrations, account-scoped analysis identity and explicit read/write units.
- Add installable wheel/console entrypoint, English contributor documentation, quality checks and CI.

## 0.1.0

Local stdio MCP with scoped Gmail discovery, Google Sheets/Excel tracking, evidence-backed proposals, analysis receipts, cached recovery, batch writes and optional local review.
