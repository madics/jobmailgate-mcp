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

Add regression tests for observable failures. Use shared helpers rather than importing another test class's setup. Test each backend and both API versions when changing shared behavior. Preserve synthetic API-call budgets; wall-clock baseline measurements are diagnostic and not cross-machine performance assertions.

Never make live account calls from offline tests. Live verification is explicitly invoked, creates its own copy and must confirm the source is unchanged. Never test writes against the active document.

Use small logical commits. Keep bulk formatting changes separate from behavior changes. Describe the problem, resulting behavior and validation in pull requests. Breaking contract changes require migration notes; v1 remains supported throughout 0.2.x.

Do not commit personal configuration, source spreadsheets, authorization files, state or audit logs. Open an issue with synthetic data and redacted errors. Contributions are under the repository's MIT license.
