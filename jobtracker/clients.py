"""Reuse authenticated API clients within an operation, never across accounts."""
from typing import Any, Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

CURRENT: ContextVar[dict[str, Any] | None] = ContextVar('api_clients', default=None)


@contextmanager
def session() -> Iterator[Any]:
    if CURRENT.get() is not None:
        yield
        return
    token = CURRENT.set({})
    try:
        yield
    finally:
        CURRENT.reset(token)


def get(name: Any, factory: Any) -> Any:
    from .runtime import current
    factory = current().providers.get(name, factory)
    cache = CURRENT.get()
    if cache is None:
        return factory()
    if name not in cache:
        cache[name] = factory()
    return cache[name]
