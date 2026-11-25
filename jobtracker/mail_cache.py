"""Compatibility import; implementation lives in adapters.mail_cache."""
import sys
from jobtracker.adapters.mail_cache import __name__ as _target
from importlib import import_module
sys.modules[__name__] = import_module(_target)
