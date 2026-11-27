"""Compatibility import; implementation lives in adapters.mail_cache."""

import sys
from importlib import import_module

from jobmailgate.adapters.mail_cache import __name__ as _target
from jobmailgate.adapters.mail_cache import (
    account_key as account_key,
)
from jobmailgate.adapters.mail_cache import (
    body as body,
)
from jobmailgate.adapters.mail_cache import (
    get as get,
)
from jobmailgate.adapters.mail_cache import (
    put as put,
)

sys.modules[__name__] = import_module(_target)
