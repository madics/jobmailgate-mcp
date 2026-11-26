"""Compatibility import; implementation lives in application.assignments."""

import sys
from importlib import import_module

from jobtracker.application.assignments import (
    MAX_PAGE as MAX_PAGE,
)
from jobtracker.application.assignments import (
    MAX_READ as MAX_READ,
)
from jobtracker.application.assignments import __name__ as _target
from jobtracker.application.assignments import (
    _ids as _ids,
)
from jobtracker.application.assignments import (
    _page as _page,
)
from jobtracker.application.assignments import (
    _search_in_catalog as _search_in_catalog,
)
from jobtracker.application.assignments import (
    assign as assign,
)
from jobtracker.application.assignments import (
    list_headers as list_headers,
)
from jobtracker.application.assignments import (
    read_candidates as read_candidates,
)
from jobtracker.application.assignments import (
    search as search,
)

sys.modules[__name__] = import_module(_target)
