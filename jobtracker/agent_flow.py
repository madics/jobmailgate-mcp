from jobtracker.application.assignments import (
    MAX_PAGE as MAX_PAGE,
    MAX_READ as MAX_READ,
    _page as _page,
    _ids as _ids,
    list_headers as list_headers,
    search as search,
    _search_in_catalog as _search_in_catalog,
    read_candidates as read_candidates,
    assign as assign,
)
"""Compatibility import; implementation lives in application.assignments."""
import sys
from jobtracker.application.assignments import __name__ as _target
from importlib import import_module
sys.modules[__name__] = import_module(_target)
