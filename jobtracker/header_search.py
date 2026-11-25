"""Compatibility import; implementation lives in adapters.header_search."""
import sys
from jobtracker.adapters.header_search import __name__ as _target
from importlib import import_module
sys.modules[__name__] = import_module(_target)
