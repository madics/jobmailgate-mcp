"""Compatibility import; implementation lives in application.discovery."""

import sys
from importlib import import_module

from jobtracker.application.discovery import __name__ as _target
from jobtracker.application.discovery import (
    call as call,
)
from jobtracker.application.discovery import (
    complete as complete,
)
from jobtracker.application.discovery import (
    document as document,
)
from jobtracker.application.discovery import (
    history as history,
)
from jobtracker.application.discovery import (
    identifiers as identifiers,
)
from jobtracker.application.discovery import (
    list_headers as list_headers,
)
from jobtracker.application.discovery import (
    scope as scope,
)
from jobtracker.application.discovery import (
    search_jobs as search_jobs,
)
from jobtracker.application.discovery import (
    source_identity as source_identity,
)
from jobtracker.application.discovery import (
    status as status,
)

sys.modules[__name__] = import_module(_target)
