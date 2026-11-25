from jobtracker.application.evidence import (
    VERSION as VERSION,
    validate as validate,
)
"""Compatibility import; implementation lives in application.evidence."""
import sys
from jobtracker.application.evidence import __name__ as _target
from importlib import import_module
sys.modules[__name__] = import_module(_target)
