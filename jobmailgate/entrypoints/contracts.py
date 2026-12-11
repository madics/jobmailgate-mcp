"""Bind response schemas to existing transport adapters without duplicating use cases."""

from functools import wraps
from inspect import signature
from typing import Annotated, Any, Callable, Literal, TypeVar

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, ToolAnnotations
from pydantic import BaseModel, Field, ValidationError

from jobmailgate.domain.errors import ApplicationError, ErrorCode

F = TypeVar("F", bound=Callable[..., Any])

INPUTS: dict[str, Any] = {
    "mode": Literal["updates", "reconcile", "cached"],
    "scan": Literal["auto", "full"],
    "outcome": Literal["no_change", "proposal_created", "needs_attention"],
    "offset": Annotated[int, Field(ge=0, description="Zero-based page offset.")],
    "limit": Annotated[int, Field(ge=1, le=100, description="Maximum items returned.")],
    "job_ids": Annotated[list[str], Field(min_length=1, max_length=500)],
    "message_ids": Annotated[list[str], Field(min_length=1, max_length=50)],
    "proposal_ids": Annotated[list[str], Field(min_length=1, max_length=500)],
}


def annotations(name: str) -> ToolAnnotations:
    """Describe actual effects, including local delivery/read bookkeeping."""
    readonly = name in {
        "get_run_status",
        "read_application_history",
        "review_status",
        "list_header_candidates",
        "get_workspace_status",
        "get_diagnostics",
        "get_review_batch",
    }
    return ToolAnnotations(
        readOnlyHint=readonly,
        destructiveHint=name in {"apply_changes", "assign_candidate_messages"},
        idempotentHint=readonly or name == "apply_changes",
        openWorldHint=name
        not in {"get_run_status", "get_workspace_status", "get_diagnostics", "get_review_batch"},
    )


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

    parameters = [
        parameter.replace(
            annotation=(
                Annotated[list[str], Field(max_length=500)]
                if name == "message_ids" and function.__name__ == "finish"
                else parameter.annotation
                if name == "job_ids" and parameter.default is None
                else INPUTS.get(name, parameter.annotation)
                if name != "limit" or parameter.default is not None
                else Annotated[int, Field(ge=1, le=100)] | None
            )
        )
        for name, parameter in signature(function).parameters.items()
    ]
    setattr(
        handler,
        "__signature__",
        signature(function).replace(parameters=parameters, return_annotation=result_type),
    )
    handler.__annotations__ = {p.name: p.annotation for p in parameters}
    handler.__annotations__["return"] = result_type
    return handler


def typed_tool(server: FastMCP, name: str, result_type: type[BaseModel]) -> Callable[[F], F]:
    def register(function: F) -> F:
        server.add_tool(
            validated_result(function, result_type), name=name, annotations=annotations(name)
        )
        return function

    return register
