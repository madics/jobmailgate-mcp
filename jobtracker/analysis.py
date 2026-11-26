"""Compatibility import; implementation lives in application.evidence."""

import sys
from importlib import import_module

from jobtracker.application.evidence import (
    VERSION as VERSION,
)
from jobtracker.application.evidence import __name__ as _target
from jobtracker.application.evidence import (
    validate as validate,
)

sys.modules[__name__] = import_module(_target)
