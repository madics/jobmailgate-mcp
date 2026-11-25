"""Per-operation measurements; decoded JSON sizes are not network or model billing."""
from typing import Any, Callable, Iterator
import json
import time
from contextlib import contextmanager
from contextvars import ContextVar

CURRENT: ContextVar[dict[str, int | float] | None] = ContextVar('operation_metrics', default=None)


def add(name: Any, amount: int | float=1) -> Any:
    current = CURRENT.get()
    if current is not None:
        current[name] = current.get(name, 0) + amount


@contextmanager
def measure(name: Any) -> Iterator[Any]:
    started = time.perf_counter()
    try:
        yield
    finally:
        add(name + '_ms', round((time.perf_counter() - started) * 1000, 2))


def response_size(value: Any) -> Any:
    add('decoded_response_bytes', len(json.dumps(value, ensure_ascii=False).encode('utf-8')))
    return value


@contextmanager
def collect() -> Iterator[Any]:
    from . import clients
    values: dict[str, int | float] = {}
    parent = CURRENT.get()
    token = CURRENT.set(values)
    try:
        with clients.session(), measure('total'):
            yield values
    finally:
        CURRENT.reset(token)
        if parent is not None:
            for key, value in values.items():
                parent[key] = parent.get(key, 0) + value
