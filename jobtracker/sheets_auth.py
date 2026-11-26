"""Compatibility import; implementation lives in adapters.sheets_auth."""

import sys
from importlib import import_module

from jobtracker.adapters.sheets_auth import __name__ as _target
from jobtracker.adapters.sheets_auth import (
    api as api,
)
from jobtracker.adapters.sheets_auth import (
    authorize as authorize,
)
from jobtracker.adapters.sheets_auth import (
    complete_setup as complete_setup,
)
from jobtracker.adapters.sheets_auth import (
    credentials as credentials,
)
from jobtracker.adapters.sheets_auth import (
    pending_path as pending_path,
)
from jobtracker.adapters.sheets_auth import (
    save_credentials as save_credentials,
)
from jobtracker.adapters.sheets_auth import (
    token_path as token_path,
)
from jobtracker.adapters.sheets_auth import (
    validate_selection as validate_selection,
)

sys.modules[__name__] = import_module(_target)
