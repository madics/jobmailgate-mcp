from jobtracker.adapters.header_search import (
    HEADERS as HEADERS,
    COMPANY_QUALIFIERS as COMPANY_QUALIFIERS,
    GENERIC_COMPANIES as GENERIC_COMPANIES,
    _phrase as _phrase,
    company_names as company_names,
    queries as queries,
    metadata as metadata,
    classify as classify,
    discover as discover,
)
"""Compatibility import; implementation lives in adapters.header_search."""
import sys
from jobtracker.adapters.header_search import __name__ as _target
from importlib import import_module
sys.modules[__name__] = import_module(_target)
