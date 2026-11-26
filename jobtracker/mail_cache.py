"""Compatibility import; implementation lives in adapters.mail_cache."""

import sys
from importlib import import_module

from jobtracker.adapters.mail_cache import __name__ as _target
from jobtracker.adapters.mail_cache import (
    account_key as account_key,
)
from jobtracker.adapters.mail_cache import (
    body as body,
)
from jobtracker.adapters.mail_cache import (
    get as get,
)
from jobtracker.adapters.mail_cache import (
    put as put,
)

sys.modules[__name__] = import_module(_target)
