# Contributing

Use Python 3.13 or 3.14 and uv. Install the locked development environment with `uv sync --locked`. Tests do not need Google credentials or personal job data.

```text
uv run ruff check .
uv run ruff format --check .
uv run mypy
uv run coverage run -m unittest discover -s tests
uv run coverage report
uv build --no-build-isolation
```

Keep domain code independent of providers, application workflows independent of transport, SQL in the SQLite adapter's named statements, and external document representations inside adapters. Root-level compatibility facades are not new implementation locations. Google API objects and legacy JSON documents require dynamic adapter-boundary types; keep new public contracts explicit.

Catalog rows read from a table use `CatalogRow`; after SQLite assigns an identity,
application workflows use `ActiveCatalogRow`, while missing jobs are
`InactiveCatalogRow` records. Analysis validation accepts `HistoryRow` entries and
returns `AnalysisFactsInput`. Keep these contracts through callers instead of replacing
them with dynamic dictionaries. `tests/typecheck_contracts.py` is included in the
standard mypy run and checks representative call sites.

Add regression tests for observable failures. Use shared helpers rather than importing another test class's setup. Test each backend and both API versions when changing shared behavior. Preserve synthetic API-call budgets; wall-clock baseline measurements are diagnostic and not cross-machine performance assertions.

Never make live account calls from offline tests. Live verification is explicitly invoked, creates its own copy and must confirm the source is unchanged. Never test writes against the active document.

Use small logical commits. Keep bulk formatting changes separate from behavior changes. Describe the problem, resulting behavior and validation in pull requests. Document breaking contract changes in the migration guide. JobMailGate API v1 remains available as a compatibility interface.

Do not commit personal configuration, source spreadsheets, authorization files, state or audit logs. Open an issue with synthetic data and redacted errors. Contributions are under the repository's MIT license.

## Following a request through the code

For a concrete example, follow `propose_changes` in `jobmailgate/entrypoints/mcp.py`.
The v2 tool accepts the `Proposal` model from `domain/models.py`, then calls
`application/writes.py:create`. That service checks the proposal with
`application/proposals.py:validate`, asks the selected backend to prepare its conflict
baseline, and saves it through `SQLiteRepository.save_proposal`. The matching
`apply_changes` tool calls `application/writes.py:apply_changes`, which dispatches to
`adapters/excel_writer.py` or `adapters/sheets_writer.py`. The Sheets writer journals
and verifies each chunk before returning results. `tracing.py` wraps the transport
response and assigns a trace ID. Search the audit log by that ID when debugging.

Place transport shape validation in the Pydantic models or entrypoint contracts.
Put business rules shared by both transports and backends in application services;
for example, source ownership checks belong in `proposals.validate`. Provider-specific
constraints and conversion belong in the corresponding adapter. Add named repository
operations for persistence, keeping related changes in one transaction. Application services use named repository operations rather than opening SQLite
connections. Keep validation in the service and preserve transaction boundaries when
adding repository operations.

## Offline development and tests

Use the `tests/helpers` fake Gmail and Sheets services and temporary state directories;
see `tests/test_batch.py` for a complete fake Sheets write and `tests/test_runs.py` for
a discovery run. For example, after `uv sync --locked`, run:

```text
uv run python -m unittest discover -s tests -p test_batch.py
uv run python -m unittest discover -s tests -p test_runs.py
```

To add a regression test, arrange synthetic jobs and responses with the relevant
fixture, inject a failure using `unittest.mock.patch`, call the public workflow, and
assert both the returned result and any durable state or provider calls. The fixtures
use temporary files and fake APIs; no Google login, real spreadsheet, or personal data
is needed. Run the full checks above before committing.

The root-level modules such as `jobmailgate.batch`, `jobmailgate.runs`, and
`jobmailgate.store` are compatibility aliases. They replace their module entry using
`sys.modules`, so patches through an old import affect the implementation module too.
When navigating or adding code, open the corresponding `application/` or `adapters/`
module instead of editing the alias. Keep the aliases for existing integrations.

The former `jobtracker` package is a compatibility shim. Its import hook redirects legacy module names to the same `jobmailgate` module objects, so settings and repository state are not duplicated. All new implementation belongs in `jobmailgate`. `tests/test_branding.py` covers naming compatibility, and the installed-wheel smoke check exercises both old and new launchers.
