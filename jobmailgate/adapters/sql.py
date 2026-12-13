"""Named SQLite statements. Bind values separately; never accept caller SQL."""

from typing import Any

ASSIGNMENTS_LIST_HEADERS_FROM = "FROM header_candidates h LEFT JOIN candidate_reads r ON r.job_id=h.job_id AND r.message_id=h.message_id LEFT JOIN agent_assignments a ON a.job_id=h.job_id AND a.message_id=h.message_id WHERE h.job_id=? AND h.active=1 AND NOT EXISTS(SELECT 1 FROM messages m WHERE m.job_id=h.job_id AND m.message_id=h.message_id AND m.state='rejected')"

ASSIGNMENTS_LIST_HEADERS_SELECT = "SELECT count(*) AS n "

ASSIGNMENTS_LIST_HEADERS_SELECT_2 = "SELECT h.*,r.read_at,a.case_id AS assigned_case_id "

ASSIGNMENTS__SEARCH_IN_CATALOG_SELECT = "SELECT message_id FROM header_candidates WHERE job_id=?"

ASSIGNMENTS__SEARCH_IN_CATALOG_SELECT_2 = (
    "SELECT message_id FROM messages WHERE job_id=? AND state='rejected'"
)

ASSIGNMENTS__SEARCH_IN_CATALOG_SELECT_3 = "SELECT thread_id FROM messages WHERE job_id=? AND state='approved' AND thread_id<>'' UNION SELECT h.thread_id FROM header_candidates h JOIN agent_assignments a ON a.job_id=h.job_id AND a.message_id=h.message_id WHERE h.job_id=? AND h.thread_id<>''"

ASSIGNMENTS__SEARCH_IN_CATALOG_UPDATE = "UPDATE header_candidates SET active=0 WHERE job_id=?"

ASSIGNMENTS__SEARCH_IN_CATALOG_INSERT = "INSERT INTO header_candidates(job_id,message_id,thread_id,metadata,classification,signals,discovered_at,active)\n                    VALUES(?,?,?,?,?,?,?,1) ON CONFLICT(job_id,message_id) DO UPDATE SET\n                    thread_id=excluded.thread_id,metadata=excluded.metadata,classification=excluded.classification,\n                    signals=excluded.signals,discovered_at=excluded.discovered_at,active=1"

ASSIGNMENTS__SEARCH_IN_CATALOG_INSERT_2 = "INSERT INTO scans(job_id,start_date,completed_at) VALUES(?,?,?) ON CONFLICT(job_id) DO UPDATE SET start_date=excluded.start_date,completed_at=excluded.completed_at"

ASSIGNMENTS_READ_CANDIDATES_SELECT = "SELECT message_id FROM header_candidates WHERE job_id=? AND (active=1 OR EXISTS(SELECT 1 FROM agent_assignments a WHERE a.job_id=header_candidates.job_id AND a.message_id=header_candidates.message_id))"

ASSIGNMENTS_READ_CANDIDATES_SELECT_2 = (
    "SELECT message_id FROM messages WHERE job_id=? AND state='rejected'"
)

ASSIGNMENTS_READ_CANDIDATES_INSERT = "INSERT OR REPLACE INTO candidate_reads VALUES(?,?,?)"

ASSIGNMENTS_ASSIGN_SELECT = "SELECT 1 FROM cases WHERE id=? AND job_id=?"

ASSIGNMENTS_ASSIGN_SELECT_2 = "SELECT * FROM header_candidates WHERE job_id=? AND message_id=?"

ASSIGNMENTS_ASSIGN_SELECT_3 = "SELECT 1 FROM candidate_reads WHERE job_id=? AND message_id=?"

ASSIGNMENTS_ASSIGN_SELECT_4 = (
    "SELECT 1 FROM messages WHERE job_id=? AND message_id=? AND state='rejected'"
)

ASSIGNMENTS_ASSIGN_SELECT_5 = "SELECT state,case_id FROM messages WHERE job_id=? AND message_id=?"

ASSIGNMENTS_ASSIGN_SELECT_6 = (
    "SELECT case_id FROM agent_assignments WHERE job_id=? AND message_id=?"
)

ASSIGNMENTS_ASSIGN_INSERT = "INSERT INTO cases VALUES(?,?,?,?)"

ASSIGNMENTS_ASSIGN_SELECT_7 = "SELECT * FROM header_candidates WHERE job_id=? AND message_id=?"

ASSIGNMENTS_ASSIGN_INSERT_2 = "INSERT INTO header_candidates(job_id,message_id,thread_id,metadata,classification,signals,discovered_at,active)\n                    VALUES(?,?,?,?,?,?,?,1) ON CONFLICT(job_id,message_id) DO NOTHING"

ASSIGNMENTS_ASSIGN_INSERT_3 = "INSERT OR REPLACE INTO candidate_reads VALUES(?,?,?)"

ASSIGNMENTS_ASSIGN_INSERT_4 = "INSERT OR REPLACE INTO agent_assignments VALUES(?,?,?,?,?)"

ASSIGNMENTS_ASSIGN_DELETE = "DELETE FROM analysis_receipts WHERE job_id=? AND message_id=?"

ASSIGNMENTS_ASSIGN_DELETE_2 = "DELETE FROM deliveries WHERE job_id=? AND message_id=?"

ASSIGNMENTS_ASSIGN_INSERT_5 = "INSERT INTO deliveries VALUES(?,?,?,?)"

CATALOG_REFRESH_SELECT = "SELECT * FROM jobs"

CATALOG_REFRESH_UPDATE = "UPDATE jobs SET active=0"

CATALOG_REFRESH_INSERT = "INSERT INTO jobs(id,company,title,url,row_number,active) VALUES(?,?,?,?,?,1) ON CONFLICT(id) DO UPDATE SET row_number=excluded.row_number,active=1"

CATALOG_REFRESH_SELECT_2 = "SELECT * FROM jobs WHERE active=0"

CATALOG_RECONCILE_SELECT = "SELECT * FROM jobs WHERE id=? AND active=0"


def CATALOG_RECONCILE_DYNAMIC(table: Any) -> Any:
    return f"SELECT 1 FROM {table} WHERE job_id=? LIMIT 1"


CATALOG_RECONCILE_DELETE = "DELETE FROM jobs WHERE id=?"

CATALOG_RECONCILE_UPDATE = (
    "UPDATE jobs SET company=?,title=?,url=?,row_number=?,active=1 WHERE id=?"
)

DISCOVERY_SCOPE_SELECT = "SELECT catalog,source_id,account FROM operation_runs WHERE id=?"

DISCOVERY_SCOPE_SELECT_2 = "SELECT 1 FROM run_jobs WHERE run_id=? AND job_id=?"

DISCOVERY_DOCUMENT_SELECT = "SELECT document_id,snapshot FROM run_documents WHERE run_id=?"

DISCOVERY_DOCUMENT_INSERT = "INSERT OR IGNORE INTO run_documents VALUES(?,?,?)"

DISCOVERY_STATUS_SELECT = (
    "SELECT summary,mode,rejection_policy,rejection_policy_version FROM operation_runs WHERE id=?"
)

DISCOVERY_STATUS_SELECT_2 = "SELECT job_id,state,error,candidate_ids,discovery_result FROM run_jobs WHERE run_id=? ORDER BY rowid"

DISCOVERY_SEARCH_JOBS_INSERT = "INSERT INTO operation_runs(id,catalog,mode,created_at,source_id,account,rejection_policy,rejection_policy_version) VALUES(?,?,?,?,?,?,?,?)"

DISCOVERY_SEARCH_JOBS_INSERT_2 = "INSERT INTO run_jobs(run_id,job_id) VALUES(?,?)"

DISCOVERY_WORK_INSERT = "INSERT INTO discovery_work(run_id,since,scan,state,catalog_count,selected_count,start_date,options) VALUES(?,?,?,?,?,?,?,?)"
DISCOVERY_WORK_SELECT = "SELECT * FROM discovery_work WHERE run_id=?"
DISCOVERY_WORK_STATE = "UPDATE discovery_work SET state=? WHERE run_id=?"
DISCOVERY_WORK_JOB_RESULT = "UPDATE run_jobs SET discovery_result=? WHERE run_id=? AND job_id=?"
DISCOVERY_JOB_SKIP = "UPDATE run_jobs SET state='skipped' WHERE run_id=? AND job_id=?"
DISCOVERY_REVIEW_SCOPE = (
    "UPDATE run_jobs SET review_window=?,new_message_ids=? WHERE run_id=? AND job_id=?"
)
DISCOVERY_WORK_RESET_FAILED = "UPDATE run_jobs SET state='pending',error=NULL,discovery_result=NULL WHERE run_id=? AND state='error'"
DISCOVERY_WORK_ACTIVE = (
    "SELECT w.run_id,w.state FROM discovery_work w JOIN operation_runs r ON r.id=w.run_id "
    "WHERE r.source_id=? AND r.account=? AND w.state IN ('queued','running','interrupted') "
    "ORDER BY r.rowid DESC LIMIT 100"
)
DISCOVERY_WORK_LATEST = (
    "SELECT w.run_id,w.state FROM discovery_work w JOIN operation_runs r ON r.id=w.run_id "
    "WHERE r.source_id=? AND r.account=? ORDER BY r.rowid DESC LIMIT 1"
)

DISCOVERY_SEARCH_JOBS_SELECT = "SELECT count(*) FROM header_candidates h JOIN mail_cache c ON c.message_id=h.message_id AND c.account=? WHERE h.job_id=? AND h.active=1 AND (c.metadata IS NOT NULL OR c.body IS NOT NULL)"

DISCOVERY_SEARCH_JOBS_SELECT_2 = "SELECT h.message_id FROM header_candidates h WHERE h.job_id=? AND h.active=1 AND NOT EXISTS(SELECT 1 FROM messages m WHERE m.job_id=h.job_id AND m.message_id=h.message_id AND m.state='rejected') AND (?<>'cached' OR EXISTS(SELECT 1 FROM mail_cache c WHERE c.message_id=h.message_id AND c.account=? AND (c.metadata IS NOT NULL OR c.body IS NOT NULL))) AND (?='reconcile' OR NOT EXISTS(SELECT 1 FROM analysis_results a JOIN analysis_receipts v ON v.job_id=a.job_id AND v.message_id=a.message_id AND v.account=a.account WHERE a.job_id=h.job_id AND a.message_id=h.message_id AND a.account=? AND v.version=? AND a.outcome IN ('no_change','proposal_created')))"

DISCOVERY_SEARCH_JOBS_DELETE = (
    "DELETE FROM analysis_receipts WHERE job_id=? AND message_id=? AND account=?"
)

DISCOVERY_SEARCH_JOBS_UPDATE = (
    "UPDATE run_jobs SET candidate_ids=?,state='discovered' WHERE run_id=? AND job_id=?"
)

DISCOVERY_SEARCH_JOBS_SELECT_3 = "SELECT id FROM proposals WHERE job_id=? AND state='pending'"

DISCOVERY_SEARCH_JOBS_UPDATE_2 = (
    "UPDATE run_jobs SET state='error',error=? WHERE run_id=? AND job_id=?"
)

DISCOVERY_SEARCH_JOBS_SELECT_4 = "SELECT count(DISTINCT h.message_id) AS n FROM header_candidates h JOIN run_jobs r ON h.job_id=r.job_id WHERE r.run_id=? AND h.active=1"

DISCOVERY_SEARCH_JOBS_UPDATE_3 = "UPDATE operation_runs SET summary=? WHERE id=?"

DISCOVERY_LIST_HEADERS_SELECT = "SELECT candidate_ids FROM run_jobs WHERE run_id=? AND job_id=?"

DISCOVERY_COMPLETE_SELECT = "SELECT candidate_ids,state FROM run_jobs WHERE run_id=? AND job_id=?"

DISCOVERY_COMPLETE_SELECT_2 = "SELECT 1 FROM proposal_context c JOIN proposals p ON p.id=c.proposal_id WHERE c.run_id=? AND p.job_id=? AND p.state='applied'"

DISCOVERY_COMPLETE_DELETE = (
    "DELETE FROM analysis_receipts WHERE job_id=? AND message_id=? AND account=?"
)

DISCOVERY_COMPLETE_UPDATE = "UPDATE run_jobs SET state='pending' WHERE run_id=? AND job_id=?"

DISCOVERY_COMPLETE_INSERT = "INSERT OR REPLACE INTO analysis_results VALUES(?,?,?,?,?,?,?)"

DISCOVERY_COMPLETE_INSERT_2 = "INSERT OR REPLACE INTO analysis_receipts VALUES(?,?,?,?,?,?)"

DISCOVERY_COMPLETE_SELECT_3 = "SELECT a.message_id FROM analysis_results a JOIN analysis_receipts v ON a.job_id=v.job_id AND a.message_id=v.message_id AND a.account=v.account WHERE a.job_id=? AND a.account=? AND v.version=? AND a.outcome IN ('no_change','proposal_created')"

DISCOVERY_COMPLETE_UPDATE_2 = "UPDATE run_jobs SET state=? WHERE run_id=? AND job_id=?"

EVIDENCE_VALIDATE_SELECT = "SELECT message_id FROM agent_assignments WHERE job_id=?"

EVIDENCE_VALIDATE_SELECT_2 = "SELECT message_id FROM messages WHERE job_id=? AND state='approved'"

EVIDENCE_VALIDATE_SELECT_3 = "SELECT message_id FROM candidate_reads WHERE job_id=?"

EVIDENCE_VALIDATE_SELECT_4 = "SELECT message_id FROM deliveries WHERE job_id=?"

PROPOSALS_VALIDATE_SELECT = "SELECT id FROM cases WHERE job_id=?"

PROPOSALS_VALIDATE_SELECT_2 = (
    "SELECT case_id,message_id FROM messages WHERE job_id=? AND state='approved'"
)

PROPOSALS_VALIDATE_SELECT_3 = "SELECT a.case_id,a.message_id FROM agent_assignments a WHERE a.job_id=? AND NOT EXISTS (SELECT 1 FROM messages m WHERE m.job_id=a.job_id AND m.message_id=a.message_id AND m.state IN ('approved','rejected'))"

REVIEW_STATUS_SELECT = "SELECT state,count(*) n FROM messages WHERE job_id=? GROUP BY state"

REVIEW_STATUS_SELECT_2 = "SELECT a.classification,count(*) n FROM candidate_assessments a JOIN messages m ON a.job_id=m.job_id AND a.message_id=m.message_id WHERE a.job_id=? AND m.state='pending' AND a.version=? GROUP BY a.classification"

REVIEW_STATUS_SELECT_3 = "SELECT id,label FROM cases WHERE job_id=? ORDER BY created_at"

REVIEW_STATUS_SELECT_4 = "SELECT completed_at FROM scans WHERE job_id=?"

REVIEW_STATUS_SELECT_5 = "SELECT MAX(delivered_at) AS last_read FROM deliveries WHERE job_id=?"

REVIEW_STATUS_SELECT_6 = "SELECT count(*) AS n FROM header_candidates WHERE job_id=? AND active=1"

REVIEW_STATUS_SELECT_7 = "SELECT count(*) AS n FROM agent_assignments WHERE job_id=?"

REVIEW_STATUS_SELECT_8 = "SELECT r.run_id,r.state,r.error FROM run_jobs r JOIN operation_runs o ON o.id=r.run_id WHERE r.job_id=? ORDER BY o.created_at DESC LIMIT 5"

REVIEW_STATUS_SELECT_9 = "SELECT id FROM proposals WHERE job_id=? AND state='pending'"

REVIEW_CONTEXT_SELECT = "SELECT job_id FROM scans WHERE completed_at IS NOT NULL UNION SELECT job_id FROM messages UNION SELECT job_id FROM proposals UNION SELECT job_id FROM run_jobs"

REVIEW_CONTEXT_SELECT_2 = "SELECT 1 FROM scans WHERE job_id=? AND completed_at IS NOT NULL"

REVIEW_CONTEXT_SELECT_3 = "SELECT count(*) AS n FROM header_candidates WHERE job_id=? AND active=1"

REVIEW_CONTEXT_SELECT_4 = "SELECT count(*) AS n FROM agent_assignments WHERE job_id=?"

REVIEW_CONTEXT_SELECT_5 = "SELECT * FROM cases WHERE job_id=? ORDER BY created_at"

REVIEW_CONTEXT_SELECT_6 = "SELECT p.*,d.outcome FROM proposals p LEFT JOIN document_proposals d ON p.id=d.proposal_id WHERE p.job_id=? AND p.state='pending'"

REVIEW_CONTEXT_SELECT_7 = "SELECT r.state,r.error,o.created_at FROM run_jobs r JOIN operation_runs o ON o.id=r.run_id WHERE r.job_id=? ORDER BY o.created_at DESC LIMIT 20"

REVIEW_CONTEXT_SELECT_8 = (
    "SELECT id,state,created_at FROM proposals WHERE job_id=? ORDER BY created_at DESC LIMIT 20"
)

REVIEW_CONTEXT_SELECT_9 = "SELECT b.id,b.outcome,b.created_at FROM write_batches b JOIN json_each(b.proposal_ids) j JOIN proposals p ON p.id=j.value WHERE p.job_id=? ORDER BY b.created_at DESC LIMIT 20"

REVIEW_CONTEXT_SELECT_10 = "SELECT m.*,a.classification,a.signals,a.version FROM messages m LEFT JOIN candidate_assessments a ON a.job_id=m.job_id AND a.message_id=m.message_id WHERE m.job_id=? ORDER BY json_extract(m.snapshot,'$.internal_date')"

REVIEW_CORRECT_SELECT = "SELECT * FROM messages WHERE job_id=?"

REVIEW_CORRECT_SELECT_2 = "SELECT id FROM cases WHERE job_id=?"

REVIEW_CORRECT_INSERT = "INSERT INTO cases VALUES(?,?,?,?)"

REVIEW_CORRECT_UPDATE = "UPDATE messages SET state=?, case_id=? WHERE job_id=? AND message_id=?"

REVIEW_CORRECT_DELETE = "DELETE FROM agent_assignments WHERE job_id=? AND message_id=?"

REVIEW_CORRECT_DELETE_2 = "DELETE FROM deliveries WHERE job_id=? AND message_id=?"

WRITES_CREATE_INSERT = "INSERT INTO proposals VALUES(?,?,?,?,?,?)"

WRITES_CREATE_INSERT_2 = "INSERT INTO proposal_context VALUES(?,?,?,?)"

WRITES_CREATE_DELETE = "DELETE FROM analysis_receipts WHERE job_id=? AND message_id=? AND account=?"

WRITES_LOAD_PROPOSALS_SELECT = "SELECT p.*,c.version,c.relevant FROM proposals p LEFT JOIN proposal_context c ON p.id=c.proposal_id WHERE p.id=?"
