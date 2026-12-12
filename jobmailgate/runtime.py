"""Small application factory and per-invocation dependency scope."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import lru_cache
from types import MappingProxyType
from typing import Any, Callable, Iterator, Mapping

from .domain.ports import TableBackend
from .settings import Settings


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class Application:
    settings: Settings
    clock: Callable[[], datetime] = utc_now
    table_override: TableBackend | None = None
    providers: Mapping[str, Callable[[], Any]] = field(default_factory=lambda: MappingProxyType({}))

    @property
    def repository(self) -> Any:
        from .adapters.database import SQLiteRepository

        return SQLiteRepository(self.settings.state)

    @contextmanager
    def scope(self) -> Iterator["Application"]:
        token = CURRENT.set(self)
        try:
            yield self
        finally:
            CURRENT.reset(token)

    @property
    def table(self) -> TableBackend:
        if self.table_override is not None:
            return self.table_override
        from .adapters.backends import ExcelBackend, SheetsBackend

        return SheetsBackend() if self.settings.backend == "sheets" else ExcelBackend()


CURRENT: ContextVar[Application | None] = ContextVar("application", default=None)
SCOPED_CANDIDATES: ContextVar[bool] = ContextVar("scoped_candidates", default=False)


@lru_cache(maxsize=1)
def _default() -> Application:
    return Application(Settings.load())


def current() -> Application:
    return CURRENT.get() or _default()


def create_application(
    settings: Settings | None = None,
    *,
    clock: Callable[[], datetime] = utc_now,
    table: TableBackend | None = None,
    providers: Mapping[str, Callable[[], Any]] | None = None,
) -> Application:
    app = Application(
        settings or Settings.load(), clock, table, MappingProxyType(dict(providers or {}))
    )
    app.repository.initialize()
    return app
