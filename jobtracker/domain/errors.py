"""Errors meaningful to callers, independent of transport/provider libraries."""
from enum import StrEnum
from typing import TypedDict


class ErrorCode(StrEnum):
    INVALID_INPUT = "invalid_input"
    AUTHORIZATION = "authorization"
    NOT_FOUND = "not_found"
    CONFLICT = "conflict"
    UPSTREAM = "upstream_failure"
    UNCERTAIN = "uncertain_write"
    INTERNAL = "internal_error"


class ErrorInfo(TypedDict):
    code: str
    message: str
    retryable: bool
    details: dict[str, str]


class ApplicationError(Exception):
    def __init__(self, code: ErrorCode, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable

    def response(self) -> ErrorInfo:
        return {"code": self.code.value, "message": str(self),
                "retryable": self.retryable, "details": {}}


class ConflictError(ApplicationError):
    def __init__(self, message: str) -> None:
        super().__init__(ErrorCode.CONFLICT, message)


class UncertainWriteError(ApplicationError):
    def __init__(self, message: str) -> None:
        super().__init__(ErrorCode.UNCERTAIN, message)
