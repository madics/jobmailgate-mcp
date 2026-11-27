"""Compatibility import; implementation lives in adapters.gmail."""

import sys
from importlib import import_module

from jobmailgate.adapters.gmail import __name__ as _target
from jobmailgate.adapters.gmail import (
    _service as _service,
)
from jobmailgate.adapters.gmail import (
    approved as approved,
)
from jobmailgate.adapters.gmail import (
    assess_pending as assess_pending,
)
from jobmailgate.adapters.gmail import (
    message_data as message_data,
)
from jobmailgate.adapters.gmail import (
    search as search,
)
from jobmailgate.adapters.gmail import (
    service as service,
)

sys.modules[__name__] = import_module(_target)
