from jobtracker.application.proposals import (
    CASE_HEADERS as CASE_HEADERS,
    STAGE_HEADERS as STAGE_HEADERS,
    validate as validate,
    create as create,
    safe as safe,
    sheet_with_headers as sheet_with_headers,
    apply as apply,
)
"""Compatibility import; implementation lives in application.proposals."""
import sys
from jobtracker.application.proposals import __name__ as _target
from importlib import import_module
sys.modules[__name__] = import_module(_target)
