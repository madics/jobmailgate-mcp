"""Compatibility import; implementation lives in adapters.sheets_auth."""
import sys
from jobtracker.adapters.sheets_auth import __name__ as _target
from importlib import import_module
sys.modules[__name__] = import_module(_target)
