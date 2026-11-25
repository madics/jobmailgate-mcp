"""Compatibility import; implementation lives in application.catalog."""
import sys
from jobtracker.application.catalog import __name__ as _target
from importlib import import_module
sys.modules[__name__] = import_module(_target)
