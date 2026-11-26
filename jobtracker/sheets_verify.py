"""Compatibility import; implementation lives in adapters.sheets_verify."""

import sys
from importlib import import_module

from jobtracker.adapters.sheets_verify import __name__ as _target
from jobtracker.adapters.sheets_verify import (
    run as run,
)

sys.modules[__name__] = import_module(_target)
