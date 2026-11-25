import json
import sqlite3
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from jobtracker import config

TRACE_ID = ContextVar('job_status_trace_id', default=None)

SCHEMA = '''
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
'''

@contextmanager
def connection():
    config.STATE.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(config.STATE / 'state.sqlite3', timeout=30)
    con.row_factory = sqlite3.Row
    try:
        con.executescript(SCHEMA)
        if 'active' not in {row['name'] for row in con.execute('PRAGMA table_info(header_candidates)')}:
            con.execute('ALTER TABLE header_candidates ADD COLUMN active INTEGER NOT NULL DEFAULT 1')
        if 'trace_id' not in {row['name'] for row in con.execute('PRAGMA table_info(document_proposals)')}:
            con.execute('ALTER TABLE document_proposals ADD COLUMN trace_id TEXT')
        for table, column in (('operation_runs','source_id'),('operation_runs','account'),('analysis_results','account')):
            if column not in {row['name'] for row in con.execute(f'PRAGMA table_info({table})')}:
                con.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT NOT NULL DEFAULT ''")
        con.execute('BEGIN IMMEDIATE')
        yield con
        con.commit()
    except BaseException:
        con.rollback()
        raise
    finally:
        con.close()

def now():
    return datetime.now(timezone.utc).isoformat()

def audit(event, **data):
    if TRACE_ID.get() is not None:
        data.setdefault('trace_id', TRACE_ID.get())
    config.LOG.mkdir(parents=True, exist_ok=True)
    with (config.LOG / 'audit.jsonl').open('a', encoding='utf-8') as f:
        f.write(json.dumps({'at': now(), 'event': event, **data}, ensure_ascii=False, default=str) + '\n')
