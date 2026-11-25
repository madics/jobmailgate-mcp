from jobtracker.application.discovery import (
    source_identity as source_identity,
    identifiers as identifiers,
    scope as scope,
    call as call,
    document as document,
    history as history,
    status as status,
    search_jobs as search_jobs,
    list_headers as list_headers,
    complete as complete,
)
"""Compatibility import; implementation lives in application.discovery."""
import sys
from jobtracker.application.discovery import __name__ as _target
from importlib import import_module
sys.modules[__name__] = import_module(_target)
