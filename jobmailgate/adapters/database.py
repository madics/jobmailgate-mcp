import json
import sqlite3
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Iterator

from jobmailgate import config
from jobmailgate.domain.records import ProposalInput

TRACE_ID: ContextVar[str | None] = ContextVar("jobmailgate_trace_id", default=None)
ACTIVE_WRITE: ContextVar[tuple[Path, sqlite3.Connection] | None] = ContextVar(
    "jobmailgate_active_write", default=None
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, company TEXT NOT NULL, title TEXT NOT NULL, url TEXT NOT NULL, row_number INTEGER NOT NULL, active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS messages(job_id TEXT NOT NULL, message_id TEXT NOT NULL, thread_id TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending', case_id TEXT, snapshot TEXT NOT NULL, PRIMARY KEY(job_id,message_id));
CREATE TABLE IF NOT EXISTS cases(id TEXT PRIMARY KEY, job_id TEXT NOT NULL, label TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS scans(job_id TEXT PRIMARY KEY, history_id TEXT, start_date TEXT, completed_at TEXT);
CREATE TABLE IF NOT EXISTS proposals(id TEXT PRIMARY KEY, job_id TEXT NOT NULL, body TEXT NOT NULL, workbook_hash TEXT NOT NULL, state TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS deliveries(job_id TEXT NOT NULL, message_id TEXT NOT NULL, case_id TEXT NOT NULL, delivered_at TEXT NOT NULL, PRIMARY KEY(job_id,message_id,case_id));
CREATE TABLE IF NOT EXISTS candidate_assessments(job_id TEXT NOT NULL, message_id TEXT NOT NULL, classification TEXT NOT NULL, signals TEXT NOT NULL, version INTEGER NOT NULL, assessed_at TEXT NOT NULL, PRIMARY KEY(job_id,message_id));
CREATE TABLE IF NOT EXISTS header_candidates(job_id TEXT NOT NULL, message_id TEXT NOT NULL, thread_id TEXT NOT NULL, metadata TEXT NOT NULL, classification TEXT NOT NULL, signals TEXT NOT NULL, discovered_at TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, PRIMARY KEY(job_id,message_id));
CREATE TABLE IF NOT EXISTS candidate_reads(job_id TEXT NOT NULL, message_id TEXT NOT NULL, read_at TEXT NOT NULL, PRIMARY KEY(job_id,message_id));
CREATE TABLE IF NOT EXISTS agent_assignments(job_id TEXT NOT NULL, message_id TEXT NOT NULL, case_id TEXT NOT NULL, source_job_id TEXT NOT NULL, assigned_at TEXT NOT NULL, PRIMARY KEY(job_id,message_id));
CREATE TABLE IF NOT EXISTS document_proposals(proposal_id TEXT PRIMARY KEY, document_id TEXT NOT NULL, snapshot TEXT NOT NULL, journal TEXT, outcome TEXT, trace_id TEXT);
CREATE TABLE IF NOT EXISTS operation_runs(id TEXT PRIMARY KEY, catalog TEXT NOT NULL, mode TEXT NOT NULL, created_at TEXT NOT NULL, summary TEXT, source_id TEXT NOT NULL DEFAULT '', account TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS run_jobs(run_id TEXT NOT NULL, job_id TEXT NOT NULL, candidate_ids TEXT NOT NULL DEFAULT '[]', state TEXT NOT NULL DEFAULT 'pending', error TEXT, PRIMARY KEY(run_id,job_id));
CREATE TABLE IF NOT EXISTS mail_cache(account TEXT NOT NULL, message_id TEXT NOT NULL, metadata TEXT, body TEXT, PRIMARY KEY(account,message_id));
CREATE TABLE IF NOT EXISTS analysis_results(job_id TEXT NOT NULL, message_id TEXT NOT NULL, outcome TEXT NOT NULL, note TEXT NOT NULL, run_id TEXT NOT NULL, completed_at TEXT NOT NULL, account TEXT NOT NULL DEFAULT '', PRIMARY KEY(job_id,message_id));
CREATE TABLE IF NOT EXISTS analysis_receipts(job_id TEXT NOT NULL, message_id TEXT NOT NULL, account TEXT NOT NULL, version INTEGER NOT NULL, facts TEXT NOT NULL, completed_at TEXT NOT NULL, PRIMARY KEY(job_id,message_id,account));
CREATE TABLE IF NOT EXISTS proposal_context(proposal_id TEXT PRIMARY KEY, run_id TEXT, version INTEGER NOT NULL, relevant TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS run_documents(run_id TEXT PRIMARY KEY, document_id TEXT NOT NULL, snapshot TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS write_batches(id TEXT PRIMARY KEY, document_id TEXT NOT NULL, proposal_ids TEXT NOT NULL, before_state TEXT NOT NULL, plan TEXT NOT NULL, outcome TEXT NOT NULL, trace_id TEXT, created_at TEXT NOT NULL);
"""

SCHEMA_VERSION = 11
_INITIALIZED: set[Path] = set()


def _migration_one(con: Any) -> Any:
    for statement in SCHEMA.split(";"):
        if statement.strip():
            con.execute(statement)
    additions = [
        ("header_candidates", "active", "INTEGER NOT NULL DEFAULT 1"),
        ("document_proposals", "trace_id", "TEXT"),
        ("operation_runs", "source_id", "TEXT NOT NULL DEFAULT ''"),
        ("operation_runs", "account", "TEXT NOT NULL DEFAULT ''"),
        ("analysis_results", "account", "TEXT NOT NULL DEFAULT ''"),
    ]
    for table, column, declaration in additions:
        if column not in {row[1] for row in con.execute(f"PRAGMA table_info({table})")}:
            con.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")


def _migration_two(con: Any) -> Any:
    columns = list(con.execute("PRAGMA table_info(analysis_results)"))
    if "account" not in {row[1] for row in columns if row[5]}:
        con.execute("ALTER TABLE analysis_results RENAME TO analysis_results_previous")
        con.execute(
            "CREATE TABLE analysis_results(job_id TEXT NOT NULL, message_id TEXT NOT NULL, outcome TEXT NOT NULL, note TEXT NOT NULL, run_id TEXT NOT NULL, completed_at TEXT NOT NULL, account TEXT NOT NULL DEFAULT '', PRIMARY KEY(job_id,message_id,account))"
        )
        con.execute(
            "INSERT INTO analysis_results SELECT job_id,message_id,outcome,note,run_id,completed_at,account FROM analysis_results_previous"
        )
        con.execute("DROP TABLE analysis_results_previous")
    for name, table, fields in [
        ("cases_job", "cases", "job_id,created_at"),
        ("headers_active", "header_candidates", "job_id,active"),
        ("proposals_pending", "proposals", "job_id,state"),
        ("assignments_case", "agent_assignments", "case_id"),
        ("receipts_account", "analysis_receipts", "job_id,account,version"),
        ("run_jobs_job", "run_jobs", "job_id,run_id"),
    ]:
        con.execute(f"CREATE INDEX IF NOT EXISTS {name} ON {table}({fields})")


def _migration_three(con: Any) -> None:
    con.execute("""CREATE TABLE discovery_checkpoints(
        source_id TEXT NOT NULL, account TEXT NOT NULL, job_id TEXT NOT NULL,
        query_fingerprint TEXT NOT NULL, scan_started_at TEXT NOT NULL,
        completed_at TEXT NOT NULL, lower_bound TEXT,
        candidate_count INTEGER NOT NULL, PRIMARY KEY(source_id,account,job_id,query_fingerprint))""")
    con.execute("""CREATE TABLE candidate_provenance(
        source_id TEXT NOT NULL, account TEXT NOT NULL, job_id TEXT NOT NULL,
        message_id TEXT NOT NULL, discovered_at TEXT NOT NULL,
        PRIMARY KEY(source_id,account,job_id,message_id))""")
    con.execute(
        "CREATE INDEX candidate_provenance_job ON candidate_provenance(source_id,account,job_id)"
    )


def _migration_four(con: Any) -> None:
    con.execute("""CREATE TABLE confirmed_writes(
        proposal_id TEXT PRIMARY KEY, source_id TEXT NOT NULL,
        account TEXT NOT NULL, confirmed_at TEXT NOT NULL)""")
    con.execute(
        "CREATE INDEX confirmed_writes_scope ON confirmed_writes(source_id,account,confirmed_at)"
    )


def _migration_five(con: Any) -> None:
    con.execute("ALTER TABLE operation_runs ADD COLUMN rejection_policy TEXT")
    con.execute("ALTER TABLE operation_runs ADD COLUMN rejection_policy_version INTEGER")


def _migration_six(con: Any) -> None:
    con.execute("ALTER TABLE candidate_provenance ADD COLUMN header TEXT")
    con.execute("ALTER TABLE candidate_provenance ADD COLUMN read_at TEXT")
    con.execute("ALTER TABLE candidate_provenance ADD COLUMN assigned_case_id TEXT")


def _migration_seven(con: Any) -> None:
    con.execute("""CREATE TABLE analysis_plans(
        id TEXT PRIMARY KEY, run_id TEXT NOT NULL, job_id TEXT NOT NULL,
        request_id TEXT NOT NULL, digest TEXT NOT NULL, message_ids TEXT NOT NULL,
        facts TEXT NOT NULL, note TEXT NOT NULL, case_ids TEXT NOT NULL,
        proposal_id TEXT UNIQUE, state TEXT NOT NULL,
        created_at TEXT NOT NULL, UNIQUE(run_id,request_id)
    )""")


def _migration_eight(con: Any) -> None:
    con.execute("""CREATE TABLE discovery_work(
        run_id TEXT PRIMARY KEY REFERENCES operation_runs(id),
        since TEXT NOT NULL, scan TEXT NOT NULL, state TEXT NOT NULL,
        catalog_count INTEGER NOT NULL, selected_count INTEGER NOT NULL,
        start_date TEXT NOT NULL
    )""")
    con.execute("ALTER TABLE run_jobs ADD COLUMN discovery_result TEXT")


def _migration_nine(con: Any) -> None:
    con.execute("ALTER TABLE discovery_work ADD COLUMN options TEXT NOT NULL DEFAULT '{}'")
    con.execute("""CREATE TABLE search_gaps(
        source_id TEXT NOT NULL, account TEXT NOT NULL, job_id TEXT NOT NULL,
        query_fingerprint TEXT NOT NULL, before_ms INTEGER,
        PRIMARY KEY(source_id, account, job_id, query_fingerprint)
    )""")


def _migration_ten(con: Any) -> None:
    con.execute("ALTER TABLE run_jobs ADD COLUMN review_window TEXT")
    con.execute("ALTER TABLE run_jobs ADD COLUMN new_message_ids TEXT")


def _migration_eleven(con: Any) -> None:
    con.execute("""CREATE TABLE administrative_proposals(
        run_id TEXT NOT NULL, request_id TEXT NOT NULL, job_id TEXT NOT NULL,
        digest TEXT NOT NULL, proposal_id TEXT NOT NULL UNIQUE,
        PRIMARY KEY(run_id,request_id)
    )""")


MIGRATIONS = {
    1: _migration_one,
    2: _migration_two,
    3: _migration_three,
    4: _migration_four,
    5: _migration_five,
    6: _migration_six,
    7: _migration_seven,
    8: _migration_eight,
    9: _migration_nine,
    10: _migration_ten,
    11: _migration_eleven,
}


def initialize(state: Any = None) -> Any:
    """Adopt legacy state transactionally; back up before changing any schema."""
    import uuid
    from pathlib import Path

    from filelock import FileLock

    state = Path(state or config.STATE)
    state.mkdir(parents=True, exist_ok=True)
    path = state / "state.sqlite3"
    backup = None
    with FileLock(str(state / "database-init.lock"), timeout=30):
        existed = path.exists() and path.stat().st_size > 0
        con = sqlite3.connect(path, timeout=30, isolation_level=None)
        try:
            version = con.execute("PRAGMA user_version").fetchone()[0]
            if version > SCHEMA_VERSION:
                raise ValueError(
                    "Database schema is newer than this application; upgrade the application."
                )
            if version < SCHEMA_VERSION:
                if existed:
                    folder = state / "database-backups"
                    folder.mkdir(exist_ok=True)
                    backup = folder / (
                        "schema-" + str(version) + "-" + uuid.uuid4().hex + ".sqlite3"
                    )
                    target = sqlite3.connect(backup)
                    try:
                        con.backup(target)
                    finally:
                        target.close()
                con.execute("BEGIN IMMEDIATE")
                try:
                    for number in range(version + 1, SCHEMA_VERSION + 1):
                        MIGRATIONS[number](con)
                        con.execute(f"PRAGMA user_version={number}")
                    con.commit()
                except BaseException:
                    con.rollback()
                    raise
            con.execute("PRAGMA journal_mode=WAL")
        finally:
            con.close()
        _INITIALIZED.add(path.resolve())
    return backup


@contextmanager
def connection(write: bool = False, state: Any = None) -> Iterator[Any]:
    state = state or config.STATE
    path = state / "state.sqlite3"
    active = ACTIVE_WRITE.get()
    if active is not None:
        if path.resolve() != active[0]:
            raise RuntimeError("Cannot change state databases inside an atomic operation.")
        yield active[1]
        return
    if path.resolve() not in _INITIALIZED or not path.exists():
        # Compatibility for direct Python integrations. CLI initializes at startup.
        initialize(state)
    con = sqlite3.connect(path, timeout=30, isolation_level=None)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA busy_timeout=30000")
        if not write:
            con.execute("PRAGMA query_only=ON")
        con.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield con
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()


@contextmanager
def atomic_write() -> Iterator[Any]:
    """Share one write transaction across repository operations in one synchronous item."""
    with connection(write=True) as con:
        token = ACTIVE_WRITE.set(((config.STATE / "state.sqlite3").resolve(), con))
        try:
            yield con
        finally:
            ACTIVE_WRITE.reset(token)


class SQLiteRepository:
    """Explicit read/write units of work bound to one state directory."""

    def __init__(self, state: Any) -> None:
        self.state = state

    def save_proposal(
        self,
        proposal_id: str,
        job_id: str,
        payload: ProposalInput,
        run_id: str,
        baseline: dict[str, Any],
        account: str,
    ) -> None:
        from jobmailgate.adapters import sql

        sources = set()
        for case in payload["cases"]:
            sources.update(case.get("sources", []))
            for stage in case.get("stages", []):
                sources.update(stage.get("sources", []))
        with self.write() as con:
            con.execute(
                sql.WRITES_CREATE_INSERT,
                (
                    proposal_id,
                    job_id,
                    json.dumps(payload, ensure_ascii=False),
                    "",
                    "pending",
                    now(),
                ),
            )
            con.execute(
                sql.WRITES_CREATE_INSERT_2,
                (proposal_id, run_id or None, 2, json.dumps(baseline, ensure_ascii=False)),
            )
            con.executemany(sql.WRITES_CREATE_DELETE, [(job_id, mid, account) for mid in sources])

    def load_proposals(self, ids: list[str]) -> list[dict[str, Any] | None]:
        from jobmailgate.adapters import sql

        with self.read() as con:
            return [
                dict(row) if row else None
                for pid in ids
                for row in [con.execute(sql.WRITES_LOAD_PROPOSALS_SELECT, (pid,)).fetchone()]
            ]

    def get_evidence_sources(self, job_id: str) -> tuple[set[str], set[str]]:
        from jobmailgate.adapters import sql

        with self.read() as con:
            assigned = {
                row[0]
                for statement in (sql.EVIDENCE_VALIDATE_SELECT, sql.EVIDENCE_VALIDATE_SELECT_2)
                for row in con.execute(statement, (job_id,))
            }
            read = {
                row[0]
                for statement in (sql.EVIDENCE_VALIDATE_SELECT_3, sql.EVIDENCE_VALIDATE_SELECT_4)
                for row in con.execute(statement, (job_id,))
            }
            return assigned, read

    def get_assignment_sources(self, job_id: str) -> tuple[set[str], set[tuple[str, str]]]:
        from jobmailgate.adapters import sql

        with self.read() as con:
            cases = {r["id"] for r in con.execute(sql.PROPOSALS_VALIDATE_SELECT, (job_id,))}
            approved = {
                (r["case_id"], r["message_id"])
                for statement in (sql.PROPOSALS_VALIDATE_SELECT_2, sql.PROPOSALS_VALIDATE_SELECT_3)
                for r in con.execute(statement, (job_id,))
            }
        return cases, approved

    def initialize(self) -> Any:
        return initialize(self.state)

    def read(self) -> Any:
        return connection(state=self.state)

    def write(self) -> Any:
        return connection(write=True, state=self.state)


def now() -> str:
    from jobmailgate.runtime import current

    return current().clock().isoformat()


def audit(event: Any, **data: Any) -> None:
    if TRACE_ID.get() is not None:
        data.setdefault("trace_id", TRACE_ID.get())
    config.LOG.mkdir(parents=True, exist_ok=True)
    with (config.LOG / "audit.jsonl").open("a", encoding="utf-8") as f:
        f.write(
            json.dumps({"at": now(), "event": event, **data}, ensure_ascii=False, default=str)
            + "\n"
        )
