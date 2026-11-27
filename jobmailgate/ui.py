"""Compatibility import; implementation lives in entrypoints.ui."""

import sys
from importlib import import_module

from jobmailgate.entrypoints.ui import (
    TEMPLATE as TEMPLATE,
)
from jobmailgate.entrypoints.ui import __name__ as _target
from jobmailgate.entrypoints.ui import (
    app as app,
)
from jobmailgate.entrypoints.ui import (
    apply_proposal as apply_proposal,
)
from jobmailgate.entrypoints.ui import (
    guard as guard,
)
from jobmailgate.entrypoints.ui import (
    index as index,
)
from jobmailgate.entrypoints.ui import (
    key as key,
)
from jobmailgate.entrypoints.ui import (
    port as port,
)
from jobmailgate.entrypoints.ui import (
    reconcile as reconcile,
)
from jobmailgate.entrypoints.ui import (
    resolve_sheets as resolve_sheets,
)
from jobmailgate.entrypoints.ui import (
    review as review,
)
from jobmailgate.entrypoints.ui import (
    run as run,
)

sys.modules[__name__] = import_module(_target)
