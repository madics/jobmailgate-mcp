"""Compatibility import; implementation lives in application.queries."""
import sys
from jobtracker.application.queries import __name__ as _target
from importlib import import_module
sys.modules[__name__] = import_module(_target)
