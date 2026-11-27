"""Compatibility import; implementation lives in adapters.header_search."""

import sys
from importlib import import_module

from jobmailgate.adapters.header_search import (
    COMPANY_QUALIFIERS as COMPANY_QUALIFIERS,
)
from jobmailgate.adapters.header_search import (
    GENERIC_COMPANIES as GENERIC_COMPANIES,
)
from jobmailgate.adapters.header_search import (
    HEADERS as HEADERS,
)
from jobmailgate.adapters.header_search import __name__ as _target
from jobmailgate.adapters.header_search import (
    _phrase as _phrase,
)
from jobmailgate.adapters.header_search import (
    classify as classify,
)
from jobmailgate.adapters.header_search import (
    company_names as company_names,
)
from jobmailgate.adapters.header_search import (
    discover as discover,
)
from jobmailgate.adapters.header_search import (
    metadata as metadata,
)
from jobmailgate.adapters.header_search import (
    queries as queries,
)

sys.modules[__name__] = import_module(_target)
