"""Compatibility import; implementation lives in application.discovery."""
import sys
from jobtracker.application.discovery import __name__ as _target
from importlib import import_module
sys.modules[__name__] = import_module(_target)
