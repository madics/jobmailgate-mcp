"""Compatibility import; implementation lives in adapters.sheets_auth."""

import sys
from importlib import import_module

from jobmailgate.adapters.sheets_auth import __name__ as _target
from jobmailgate.adapters.sheets_auth import (
    api as api,
)
from jobmailgate.adapters.sheets_auth import (
    authorize as authorize,
)
from jobmailgate.adapters.sheets_auth import (
    complete_setup as complete_setup,
)
from jobmailgate.adapters.sheets_auth import (
    credentials as credentials,
)
from jobmailgate.adapters.sheets_auth import (
    pending_path as pending_path,
)
from jobmailgate.adapters.sheets_auth import (
    save_credentials as save_credentials,
)
from jobmailgate.adapters.sheets_auth import (
    token_path as token_path,
)
from jobmailgate.adapters.sheets_auth import (
    validate_selection as validate_selection,
)

sys.modules[__name__] = import_module(_target)
