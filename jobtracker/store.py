from jobtracker.adapters.database import (
    TRACE_ID as TRACE_ID,
    SCHEMA as SCHEMA,
    SCHEMA_VERSION as SCHEMA_VERSION,
    _INITIALIZED as _INITIALIZED,
    _migration_one as _migration_one,
    _migration_two as _migration_two,
    MIGRATIONS as MIGRATIONS,
    initialize as initialize,
    connection as connection,
    SQLiteRepository as SQLiteRepository,
    now as now,
    audit as audit,
)
"""Compatibility import; implementation lives in adapters.database."""
import sys
from jobtracker.adapters.database import __name__ as _target
from importlib import import_module
sys.modules[__name__] = import_module(_target)
