"""Compatibility import; implementation lives in application.catalog."""

import sys
from importlib import import_module

from jobtracker.application.catalog import (
    CATALOG as CATALOG,
)
from jobtracker.application.catalog import __name__ as _target
from jobtracker.application.catalog import (
    application_history as application_history,
)
from jobtracker.application.catalog import (
    catalog_scope as catalog_scope,
)
from jobtracker.application.catalog import (
    fingerprint as fingerprint,
)
from jobtracker.application.catalog import (
    job as job,
)
from jobtracker.application.catalog import (
    norm as norm,
)
from jobtracker.application.catalog import (
    reconcile as reconcile,
)
from jobtracker.application.catalog import (
    refresh as refresh,
)
from jobtracker.application.catalog import (
    rows as rows,
)

sys.modules[__name__] = import_module(_target)
