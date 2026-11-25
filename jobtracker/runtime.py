"""Small application factory and per-invocation dependency scope."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import lru_cache
from typing import Callable, Iterator

from .settings import Settings
from .domain.ports import TableBackend


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class Application:
    settings: Settings
    clock: Callable[[], datetime] = utc_now

    @property
    def repository(self):
        from .adapters.database import SQLiteRepository
        return SQLiteRepository(self.settings.state)

    @contextmanager
    def scope(self) -> Iterator['Application']:
        token = CURRENT.set(self)
        try:
            yield self
        finally:
            CURRENT.reset(token)

    @property
    def table(self) -> TableBackend:
        from .adapters.backends import ExcelBackend, SheetsBackend
        return SheetsBackend() if self.settings.backend == 'sheets' else ExcelBackend()


CURRENT: ContextVar[Application | None] = ContextVar('application', default=None)


@lru_cache(maxsize=1)
def _default() -> Application:
    return Application(Settings.load())


def current() -> Application:
    return CURRENT.get() or _default()


def create_application(settings: Settings | None = None, *, clock: Callable[[], datetime] = utc_now) -> Application:
    app = Application(settings or Settings.load(), clock)
    app.repository.initialize()
    return app
