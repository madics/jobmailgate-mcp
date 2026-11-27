"""Compatibility import; implementation lives in entrypoints.mcp."""

import sys
from importlib import import_module

from jobmailgate.entrypoints.mcp import __name__ as _target
from jobmailgate.entrypoints.mcp import (
    apply_changes as apply_changes,
)
from jobmailgate.entrypoints.mcp import (
    assign_candidate_messages as assign_candidate_messages,
)
from jobmailgate.entrypoints.mcp import (
    complete_job_analysis as complete_job_analysis,
)
from jobmailgate.entrypoints.mcp import (
    create_server as create_server,
)
from jobmailgate.entrypoints.mcp import (
    list_header_candidates as list_header_candidates,
)
from jobmailgate.entrypoints.mcp import (
    list_jobs as list_jobs,
)
from jobmailgate.entrypoints.mcp import (
    main as main,
)
from jobmailgate.entrypoints.mcp import (
    mcp as mcp,
)
from jobmailgate.entrypoints.mcp import (
    propose_excel_changes as propose_excel_changes,
)
from jobmailgate.entrypoints.mcp import (
    read_application_history as read_application_history,
)
from jobmailgate.entrypoints.mcp import (
    read_approved_messages as read_approved_messages,
)
from jobmailgate.entrypoints.mcp import (
    read_candidate_messages as read_candidate_messages,
)
from jobmailgate.entrypoints.mcp import (
    read_new_approved_messages as read_new_approved_messages,
)
from jobmailgate.entrypoints.mcp import (
    review_status as review_status,
)
from jobmailgate.entrypoints.mcp import (
    search_all_jobs as search_all_jobs,
)
from jobmailgate.entrypoints.mcp import (
    search_job as search_job,
)
from jobmailgate.entrypoints.mcp import (
    search_jobs as search_jobs,
)

sys.modules[__name__] = import_module(_target)
