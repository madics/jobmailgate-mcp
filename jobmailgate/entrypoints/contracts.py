"""Bind response schemas to existing transport adapters without duplicating use cases."""

from functools import wraps
from inspect import signature
from typing import Any, Callable, TypeVar

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult
from pydantic import BaseModel, ValidationError

from jobmailgate.domain.errors import ApplicationError, ErrorCode

F = TypeVar("F", bound=Callable[..., Any])


def validated_result(
    function: Callable[..., Any], result_type: type[BaseModel]
) -> Callable[..., Any]:
    @wraps(function)
    def handler(**arguments: Any) -> CallToolResult:
        payload = function(**arguments)
        try:
            result = result_type.model_validate(payload)
        except ValidationError:
            import logging

            logging.getLogger(__name__).exception("Tool response contract failed")
            raise ApplicationError(
                ErrorCode.INTERNAL, "Response validation failed. Inspect the trace log."
            ) from None
        # FastMCP otherwise fills optional defaults, bloating every returned job/header.
        return CallToolResult(
            content=[], structuredContent=result.model_dump(mode="json", exclude_unset=True)
        )

    setattr(handler, "__signature__", signature(function).replace(return_annotation=result_type))
    handler.__annotations__ = {**function.__annotations__, "return": result_type}
    return handler


def typed_tool(server: FastMCP, name: str, result_type: type[BaseModel]) -> Callable[[F], F]:
    def register(function: F) -> F:
        server.add_tool(validated_result(function, result_type), name=name)
        return function

    return register
