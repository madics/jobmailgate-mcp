from jobtracker.application.writes import (
    create as create,
    apply_changes as apply_changes,
    load_proposals as load_proposals,
)
"""Compatibility import; implementation lives in application.writes."""
import sys
from jobtracker.application.writes import __name__ as _target
from importlib import import_module
sys.modules[__name__] = import_module(_target)
