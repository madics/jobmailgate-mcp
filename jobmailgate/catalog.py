"""Compatibility import; implementation lives in application.queries."""

import sys
from importlib import import_module

from jobmailgate.application.queries import __name__ as _target
from jobmailgate.application.queries import (
    list_jobs as list_jobs,
)

sys.modules[__name__] = import_module(_target)
