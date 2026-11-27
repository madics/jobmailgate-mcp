"""Compatibility import; implementation lives in application.writes."""

import sys
from importlib import import_module

from jobmailgate.application.writes import __name__ as _target
from jobmailgate.application.writes import (
    apply_changes as apply_changes,
)
from jobmailgate.application.writes import (
    create as create,
)
from jobmailgate.application.writes import (
    load_proposals as load_proposals,
)

sys.modules[__name__] = import_module(_target)
