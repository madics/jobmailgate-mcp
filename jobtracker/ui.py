from jobtracker.entrypoints.ui import (
    app as app,
    key as key,
    port as port,
    TEMPLATE as TEMPLATE,
    guard as guard,
    index as index,
    review as review,
    reconcile as reconcile,
    apply_proposal as apply_proposal,
    resolve_sheets as resolve_sheets,
    run as run,
)
"""Compatibility import; implementation lives in entrypoints.ui."""
import sys
from jobtracker.entrypoints.ui import __name__ as _target
from importlib import import_module
sys.modules[__name__] = import_module(_target)
