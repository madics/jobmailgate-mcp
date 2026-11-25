"""Compatibility import; implementation lives in entrypoints.mcp."""
import sys
from jobtracker.entrypoints.mcp import __name__ as _target
from importlib import import_module
sys.modules[__name__] = import_module(_target)
