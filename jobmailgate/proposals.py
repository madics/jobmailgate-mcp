"""Compatibility import; implementation lives in application.proposals."""

import sys
from importlib import import_module

from jobmailgate.application.proposals import (
    CASE_HEADERS as CASE_HEADERS,
)
from jobmailgate.application.proposals import (
    STAGE_HEADERS as STAGE_HEADERS,
)
from jobmailgate.application.proposals import __name__ as _target
from jobmailgate.application.proposals import (
    apply as apply,
)
from jobmailgate.application.proposals import (
    create as create,
)
from jobmailgate.application.proposals import (
    safe as safe,
)
from jobmailgate.application.proposals import (
    sheet_with_headers as sheet_with_headers,
)
from jobmailgate.application.proposals import (
    validate as validate,
)

sys.modules[__name__] = import_module(_target)
