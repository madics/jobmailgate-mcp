"""Compatibility import; implementation lives in entrypoints.mcp."""

import sys
from importlib import import_module

from jobtracker.entrypoints.mcp import __name__ as _target
from jobtracker.entrypoints.mcp import (
    apply_changes as apply_changes,
)
from jobtracker.entrypoints.mcp import (
    assign_candidate_messages as assign_candidate_messages,
)
from jobtracker.entrypoints.mcp import (
    complete_job_analysis as complete_job_analysis,
)
from jobtracker.entrypoints.mcp import (
    create_server as create_server,
)
from jobtracker.entrypoints.mcp import (
    list_header_candidates as list_header_candidates,
)
from jobtracker.entrypoints.mcp import (
    list_jobs as list_jobs,
)
from jobtracker.entrypoints.mcp import (
    main as main,
)
from jobtracker.entrypoints.mcp import (
    mcp as mcp,
)
from jobtracker.entrypoints.mcp import (
    propose_excel_changes as propose_excel_changes,
)
from jobtracker.entrypoints.mcp import (
    read_application_history as read_application_history,
)
from jobtracker.entrypoints.mcp import (
    read_approved_messages as read_approved_messages,
)
from jobtracker.entrypoints.mcp import (
    read_candidate_messages as read_candidate_messages,
)
from jobtracker.entrypoints.mcp import (
    read_new_approved_messages as read_new_approved_messages,
)
from jobtracker.entrypoints.mcp import (
    review_status as review_status,
)
from jobtracker.entrypoints.mcp import (
    search_all_jobs as search_all_jobs,
)
from jobtracker.entrypoints.mcp import (
    search_job as search_job,
)
from jobtracker.entrypoints.mcp import (
    search_jobs as search_jobs,
)

sys.modules[__name__] = import_module(_target)
