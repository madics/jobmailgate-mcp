"""Exact, timezone-aware Gmail discovery boundaries."""

from datetime import datetime, timedelta, timezone


def since_millis(value: str) -> int | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as error:
        raise ValueError("since must be an ISO timestamp with UTC offset") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("since must be an ISO timestamp with UTC offset")
    elapsed = parsed - datetime(1970, 1, 1, tzinfo=timezone.utc)
    millisecond = timedelta(milliseconds=1)
    return elapsed // millisecond + int(bool(elapsed % millisecond))


def gmail_after(epoch_ms: int) -> int:
    # Gmail's after: timestamp is seconds; include the preceding second and
    # apply the exact boundary to internalDate after retrieving metadata.
    return epoch_ms // 1000 - 1
