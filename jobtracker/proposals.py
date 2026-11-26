"""Compatibility import; implementation lives in application.proposals."""

import sys
from importlib import import_module

from jobtracker.application.proposals import (
    CASE_HEADERS as CASE_HEADERS,
)
from jobtracker.application.proposals import (
    STAGE_HEADERS as STAGE_HEADERS,
)
from jobtracker.application.proposals import __name__ as _target
from jobtracker.application.proposals import (
    apply as apply,
)
from jobtracker.application.proposals import (
    create as create,
)
from jobtracker.application.proposals import (
    safe as safe,
)
from jobtracker.application.proposals import (
    sheet_with_headers as sheet_with_headers,
)
from jobtracker.application.proposals import (
    validate as validate,
)

sys.modules[__name__] = import_module(_target)
