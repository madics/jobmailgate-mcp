from jobtracker.adapters.mail_cache import (
    account_key as account_key,
    get as get,
    put as put,
    body as body,
)
"""Compatibility import; implementation lives in adapters.mail_cache."""
import sys
from jobtracker.adapters.mail_cache import __name__ as _target
from importlib import import_module
sys.modules[__name__] = import_module(_target)
