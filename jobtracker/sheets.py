"""Compatibility import; implementation lives in adapters.sheets."""

import sys
from importlib import import_module

from jobtracker.adapters.sheets import (
    FIELDS as FIELDS,
)
from jobtracker.adapters.sheets import (
    STYLE_FIELDS as STYLE_FIELDS,
)
from jobtracker.adapters.sheets import (
    VALUE_FIELDS as VALUE_FIELDS,
)
from jobtracker.adapters.sheets import __name__ as _target
from jobtracker.adapters.sheets import (
    _apply_locked as _apply_locked,
)
from jobtracker.adapters.sheets import (
    application_history as application_history,
)
from jobtracker.adapters.sheets import (
    apply as apply,
)
from jobtracker.adapters.sheets import (
    binding as binding,
)
from jobtracker.adapters.sheets import (
    binding_path as binding_path,
)
from jobtracker.adapters.sheets import (
    catalog_data as catalog_data,
)
from jobtracker.adapters.sheets import (
    cell_map as cell_map,
)
from jobtracker.adapters.sheets import (
    check_document_id as check_document_id,
)
from jobtracker.adapters.sheets import (
    digest as digest,
)
from jobtracker.adapters.sheets import (
    discover_binding as discover_binding,
)
from jobtracker.adapters.sheets import (
    entered as entered,
)
from jobtracker.adapters.sheets import (
    execute as execute,
)
from jobtracker.adapters.sheets import (
    fetch as fetch,
)
from jobtracker.adapters.sheets import (
    filtered as filtered,
)
from jobtracker.adapters.sheets import (
    finish as finish,
)
from jobtracker.adapters.sheets import (
    formatting as formatting,
)
from jobtracker.adapters.sheets import (
    main_sheet as main_sheet,
)
from jobtracker.adapters.sheets import (
    managed_name as managed_name,
)
from jobtracker.adapters.sheets import (
    matches_plan as matches_plan,
)
from jobtracker.adapters.sheets import (
    prepare as prepare,
)
from jobtracker.adapters.sheets import (
    resolve_uncertain as resolve_uncertain,
)
from jobtracker.adapters.sheets import (
    rows as rows,
)
from jobtracker.adapters.sheets import (
    save_binding as save_binding,
)
from jobtracker.adapters.sheets import (
    service as service,
)
from jobtracker.adapters.sheets import (
    sheet_rows as sheet_rows,
)
from jobtracker.adapters.sheets import (
    snapshot as snapshot,
)
from jobtracker.adapters.sheets import (
    target_presentation as target_presentation,
)
from jobtracker.adapters.sheets import (
    valid_headers as valid_headers,
)
from jobtracker.adapters.sheets import (
    validate_document as validate_document,
)
from jobtracker.adapters.sheets import (
    value as value,
)
from jobtracker.adapters.sheets import (
    working_data as working_data,
)
from jobtracker.adapters.sheets import (
    write_lock as write_lock,
)

sys.modules[__name__] = import_module(_target)
