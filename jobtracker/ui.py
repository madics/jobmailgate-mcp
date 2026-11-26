"""Compatibility import; implementation lives in entrypoints.ui."""

import sys
from importlib import import_module

from jobtracker.entrypoints.ui import (
    TEMPLATE as TEMPLATE,
)
from jobtracker.entrypoints.ui import __name__ as _target
from jobtracker.entrypoints.ui import (
    app as app,
)
from jobtracker.entrypoints.ui import (
    apply_proposal as apply_proposal,
)
from jobtracker.entrypoints.ui import (
    guard as guard,
)
from jobtracker.entrypoints.ui import (
    index as index,
)
from jobtracker.entrypoints.ui import (
    key as key,
)
from jobtracker.entrypoints.ui import (
    port as port,
)
from jobtracker.entrypoints.ui import (
    reconcile as reconcile,
)
from jobtracker.entrypoints.ui import (
    resolve_sheets as resolve_sheets,
)
from jobtracker.entrypoints.ui import (
    review as review,
)
from jobtracker.entrypoints.ui import (
    run as run,
)

sys.modules[__name__] = import_module(_target)
