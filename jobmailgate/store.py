"""Compatibility import; implementation lives in adapters.database."""

import sys
from importlib import import_module

from jobmailgate.adapters.database import (
    _INITIALIZED as _INITIALIZED,
)
from jobmailgate.adapters.database import (
    MIGRATIONS as MIGRATIONS,
)
from jobmailgate.adapters.database import (
    SCHEMA as SCHEMA,
)
from jobmailgate.adapters.database import (
    SCHEMA_VERSION as SCHEMA_VERSION,
)
from jobmailgate.adapters.database import (
    TRACE_ID as TRACE_ID,
)
from jobmailgate.adapters.database import (
    SQLiteRepository as SQLiteRepository,
)
from jobmailgate.adapters.database import __name__ as _target
from jobmailgate.adapters.database import (
    _migration_one as _migration_one,
)
from jobmailgate.adapters.database import (
    _migration_two as _migration_two,
)
from jobmailgate.adapters.database import (
    audit as audit,
)
from jobmailgate.adapters.database import (
    connection as connection,
)
from jobmailgate.adapters.database import (
    initialize as initialize,
)
from jobmailgate.adapters.database import (
    now as now,
)

sys.modules[__name__] = import_module(_target)
