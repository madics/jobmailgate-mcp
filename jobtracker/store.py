"""Compatibility import; implementation lives in adapters.database."""

import sys
from importlib import import_module

from jobtracker.adapters.database import (
    _INITIALIZED as _INITIALIZED,
)
from jobtracker.adapters.database import (
    MIGRATIONS as MIGRATIONS,
)
from jobtracker.adapters.database import (
    SCHEMA as SCHEMA,
)
from jobtracker.adapters.database import (
    SCHEMA_VERSION as SCHEMA_VERSION,
)
from jobtracker.adapters.database import (
    TRACE_ID as TRACE_ID,
)
from jobtracker.adapters.database import (
    SQLiteRepository as SQLiteRepository,
)
from jobtracker.adapters.database import __name__ as _target
from jobtracker.adapters.database import (
    _migration_one as _migration_one,
)
from jobtracker.adapters.database import (
    _migration_two as _migration_two,
)
from jobtracker.adapters.database import (
    audit as audit,
)
from jobtracker.adapters.database import (
    connection as connection,
)
from jobtracker.adapters.database import (
    initialize as initialize,
)
from jobtracker.adapters.database import (
    now as now,
)

sys.modules[__name__] = import_module(_target)
