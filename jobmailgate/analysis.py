"""Compatibility import; implementation lives in application.evidence."""

import sys
from importlib import import_module

from jobmailgate.application.evidence import (
    VERSION as VERSION,
)
from jobmailgate.application.evidence import __name__ as _target
from jobmailgate.application.evidence import (
    validate as validate,
)

sys.modules[__name__] = import_module(_target)
