"""Compatibility import; implementation lives in adapters.database."""
import sys
from jobtracker.adapters.database import __name__ as _target
from importlib import import_module
sys.modules[__name__] = import_module(_target)
