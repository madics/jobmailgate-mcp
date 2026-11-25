from jobtracker.adapters.gmail import (
    service as service,
    _service as _service,
    message_data as message_data,
    assess_pending as assess_pending,
    search as search,
    approved as approved,
)
"""Compatibility import; implementation lives in adapters.gmail."""
import sys
from jobtracker.adapters.gmail import __name__ as _target
from importlib import import_module
sys.modules[__name__] = import_module(_target)
