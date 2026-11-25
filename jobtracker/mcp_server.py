from jobtracker.entrypoints.mcp import (
    mcp as mcp,
    list_jobs as list_jobs,
    search_job as search_job,
    list_header_candidates as list_header_candidates,
    read_candidate_messages as read_candidate_messages,
    assign_candidate_messages as assign_candidate_messages,
    search_all_jobs as search_all_jobs,
    review_status as review_status,
    read_application_history as read_application_history,
    read_approved_messages as read_approved_messages,
    read_new_approved_messages as read_new_approved_messages,
    propose_excel_changes as propose_excel_changes,
    search_jobs as search_jobs,
    complete_job_analysis as complete_job_analysis,
    apply_changes as apply_changes,
    create_server as create_server,
    main as main,
)
"""Compatibility import; implementation lives in entrypoints.mcp."""
import sys
from jobtracker.entrypoints.mcp import __name__ as _target
from importlib import import_module
sys.modules[__name__] = import_module(_target)
