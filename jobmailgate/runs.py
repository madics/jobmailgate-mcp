"""Compatibility import; implementation lives in application.discovery."""

import sys
from importlib import import_module

from jobmailgate.application.discovery import __name__ as _target
from jobmailgate.application.discovery import (
    call as call,
)
from jobmailgate.application.discovery import (
    complete as complete,
)
from jobmailgate.application.discovery import (
    document as document,
)
from jobmailgate.application.discovery import (
    history as history,
)
from jobmailgate.application.discovery import (
    identifiers as identifiers,
)
from jobmailgate.application.discovery import (
    list_headers as list_headers,
)
from jobmailgate.application.discovery import (
    scope as scope,
)
from jobmailgate.application.discovery import (
    search_jobs as search_jobs,
)
from jobmailgate.application.discovery import (
    source_identity as source_identity,
)
from jobmailgate.application.discovery import (
    status as status,
)

sys.modules[__name__] = import_module(_target)
