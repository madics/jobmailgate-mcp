from jobtracker.adapters.sheets_auth import (
    token_path as token_path,
    pending_path as pending_path,
    save_credentials as save_credentials,
    credentials as credentials,
    api as api,
    validate_selection as validate_selection,
    authorize as authorize,
    complete_setup as complete_setup,
)
"""Compatibility import; implementation lives in adapters.sheets_auth."""
import sys
from jobtracker.adapters.sheets_auth import __name__ as _target
from importlib import import_module
sys.modules[__name__] = import_module(_target)
