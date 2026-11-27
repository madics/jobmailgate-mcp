"""Compatibility import; implementation lives in application.catalog."""

import sys
from importlib import import_module

from jobmailgate.application.catalog import (
    CATALOG as CATALOG,
)
from jobmailgate.application.catalog import __name__ as _target
from jobmailgate.application.catalog import (
    application_history as application_history,
)
from jobmailgate.application.catalog import (
    catalog_scope as catalog_scope,
)
from jobmailgate.application.catalog import (
    fingerprint as fingerprint,
)
from jobmailgate.application.catalog import (
    job as job,
)
from jobmailgate.application.catalog import (
    norm as norm,
)
from jobmailgate.application.catalog import (
    reconcile as reconcile,
)
from jobmailgate.application.catalog import (
    refresh as refresh,
)
from jobmailgate.application.catalog import (
    rows as rows,
)

sys.modules[__name__] = import_module(_target)
