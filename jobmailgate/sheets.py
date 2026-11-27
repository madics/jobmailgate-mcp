"""Compatibility import; implementation lives in adapters.sheets."""

import sys
from importlib import import_module

from jobmailgate.adapters.sheets import (
    FIELDS as FIELDS,
)
from jobmailgate.adapters.sheets import (
    STYLE_FIELDS as STYLE_FIELDS,
)
from jobmailgate.adapters.sheets import (
    VALUE_FIELDS as VALUE_FIELDS,
)
from jobmailgate.adapters.sheets import __name__ as _target
from jobmailgate.adapters.sheets import (
    _apply_locked as _apply_locked,
)
from jobmailgate.adapters.sheets import (
    application_history as application_history,
)
from jobmailgate.adapters.sheets import (
    apply as apply,
)
from jobmailgate.adapters.sheets import (
    binding as binding,
)
from jobmailgate.adapters.sheets import (
    binding_path as binding_path,
)
from jobmailgate.adapters.sheets import (
    catalog_data as catalog_data,
)
from jobmailgate.adapters.sheets import (
    cell_map as cell_map,
)
from jobmailgate.adapters.sheets import (
    check_document_id as check_document_id,
)
from jobmailgate.adapters.sheets import (
    digest as digest,
)
from jobmailgate.adapters.sheets import (
    discover_binding as discover_binding,
)
from jobmailgate.adapters.sheets import (
    entered as entered,
)
from jobmailgate.adapters.sheets import (
    execute as execute,
)
from jobmailgate.adapters.sheets import (
    fetch as fetch,
)
from jobmailgate.adapters.sheets import (
    filtered as filtered,
)
from jobmailgate.adapters.sheets import (
    finish as finish,
)
from jobmailgate.adapters.sheets import (
    formatting as formatting,
)
from jobmailgate.adapters.sheets import (
    main_sheet as main_sheet,
)
from jobmailgate.adapters.sheets import (
    managed_name as managed_name,
)
from jobmailgate.adapters.sheets import (
    matches_plan as matches_plan,
)
from jobmailgate.adapters.sheets import (
    prepare as prepare,
)
from jobmailgate.adapters.sheets import (
    resolve_uncertain as resolve_uncertain,
)
from jobmailgate.adapters.sheets import (
    rows as rows,
)
from jobmailgate.adapters.sheets import (
    save_binding as save_binding,
)
from jobmailgate.adapters.sheets import (
    service as service,
)
from jobmailgate.adapters.sheets import (
    sheet_rows as sheet_rows,
)
from jobmailgate.adapters.sheets import (
    snapshot as snapshot,
)
from jobmailgate.adapters.sheets import (
    target_presentation as target_presentation,
)
from jobmailgate.adapters.sheets import (
    valid_headers as valid_headers,
)
from jobmailgate.adapters.sheets import (
    validate_document as validate_document,
)
from jobmailgate.adapters.sheets import (
    value as value,
)
from jobmailgate.adapters.sheets import (
    working_data as working_data,
)
from jobmailgate.adapters.sheets import (
    write_lock as write_lock,
)

sys.modules[__name__] = import_module(_target)
