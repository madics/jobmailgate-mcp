from jobtracker.adapters.sheets_verify import (
    run as run,
)
"""Compatibility import; implementation lives in adapters.sheets_verify."""
import sys
from jobtracker.adapters.sheets_verify import __name__ as _target
from importlib import import_module
sys.modules[__name__] = import_module(_target)
