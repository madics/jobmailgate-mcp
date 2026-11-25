from jobtracker.application.catalog import (
    CATALOG as CATALOG,
    catalog_scope as catalog_scope,
    fingerprint as fingerprint,
    rows as rows,
    norm as norm,
    refresh as refresh,
    job as job,
    reconcile as reconcile,
    application_history as application_history,
)
"""Compatibility import; implementation lives in application.catalog."""
import sys
from jobtracker.application.catalog import __name__ as _target
from importlib import import_module
sys.modules[__name__] = import_module(_target)
