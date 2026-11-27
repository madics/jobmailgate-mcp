"""Compatibility imports for the former jobtracker package.

Legacy imports resolve to the same modules as jobmailgate, including their state.
Only the legacy module launcher has its own file; all implementation stays in
jobmailgate. New code should import jobmailgate directly.
"""

import sys
from collections.abc import Sequence
from importlib import import_module
from importlib.abc import Loader, MetaPathFinder
from importlib.machinery import ModuleSpec
from importlib.util import find_spec, spec_from_loader
from types import ModuleType


class _LegacyImports(MetaPathFinder, Loader):
    def find_spec(
        self, fullname: str, path: Sequence[str] | None = None, target: ModuleType | None = None
    ) -> ModuleSpec | None:
        if not fullname.startswith("jobtracker.") or fullname == "jobtracker.__main__":
            return None
        canonical = find_spec("jobmailgate" + fullname.removeprefix("jobtracker"))
        if canonical is None:
            return None
        return spec_from_loader(
            fullname, self, is_package=canonical.submodule_search_locations is not None
        )

    def create_module(self, spec: ModuleSpec) -> ModuleType | None:
        return None

    def exec_module(self, module: ModuleType) -> None:
        # Replace the temporary alias module without changing canonical metadata.
        name = module.__name__
        sys.modules[name] = import_module("jobmailgate" + name.removeprefix("jobtracker"))


sys.meta_path.insert(0, _LegacyImports())
