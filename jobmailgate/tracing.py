import json
import logging
import math
import time
import uuid
from functools import lru_cache
from typing import Any

import tiktoken
from mcp import McpError, types
from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, TextContent

from . import clients, metrics, store
from .runtime import SCOPED_CANDIDATES, current


def serialized(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


@lru_cache(maxsize=1)
def token_counter() -> Any:
    try:
        encoding = tiktoken.get_encoding("o200k_base")
        return lambda text: len(encoding.encode_ordinary(text)), "o200k_base", "tiktoken"
    except Exception:
        logging.getLogger(__name__).warning("Tokenizer unavailable; using UTF-8 byte estimate.")
        return lambda text: math.ceil(len(text.encode("utf-8")) / 4), None, "utf8_bytes_div_4"


class TracedFastMCP(FastMCP):
    api_version = "v1"

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        # The SDK's tools/call wrapper turns every exception into a tool result.
        # Check the name outside that wrapper so unknown tools remain JSON-RPC errors.
        handler = self._mcp_server.request_handlers[types.CallToolRequest]

        async def routed(request: types.CallToolRequest) -> Any:
            if request.params.name not in {tool.name for tool in await self.list_tools()}:
                raise McpError(
                    types.ErrorData(code=types.INVALID_PARAMS, message="Unknown tool name.")
                )
            return await handler(request)

        self._mcp_server.request_handlers[types.CallToolRequest] = routed

    async def call_tool(self, name: Any, arguments: Any) -> Any:
        trace_id = uuid.uuid4().hex
        context_token = store.TRACE_ID.set(trace_id)
        measurement_values: dict[str, int | float] = {}
        metrics_token = metrics.CURRENT.set(measurement_values)
        clients_token = clients.CURRENT.set({})
        scope_token = SCOPED_CANDIDATES.set(self.api_version == "v2")
        started = time.perf_counter()
        try:
            store.audit("mcp_tool_started", tool=name, job_id=arguments.get("job_id"))
            count_tokens, encoding, method = token_counter()
            input_text = serialized(arguments)
            error_type = None
            try:
                if self.api_version == "v2":
                    schemas = {tool.name: tool.inputSchema for tool in await self.list_tools()}
                    if name not in schemas:
                        raise ValueError("Unknown tool name.")
                    if set(arguments) - set(schemas[name].get("properties", {})):
                        raise ValueError("Unknown tool argument.")
                result = await super().call_tool(name, arguments)
                if isinstance(result, tuple) and isinstance(result[1], dict):
                    payload = result[1]
                elif isinstance(result, dict):
                    payload = result
                elif isinstance(result, CallToolResult):
                    payload = result.structuredContent
                elif (
                    isinstance(result, list)
                    and len(result) == 1
                    and isinstance(result[0], TextContent)
                ):
                    payload = json.loads(result[0].text)
                else:
                    raise TypeError("Traced tools must return structured dictionaries.")
                if not isinstance(payload, dict):
                    raise TypeError("Traced tools must return structured dictionaries.")
            except Exception as error:
                error_type = type(error).__name__
                if self.api_version == "v1":
                    payload = {"error": str(error)}
                else:
                    from .domain.errors import ApplicationError, ErrorCode

                    cause: BaseException = error
                    while not isinstance(cause, ApplicationError) and cause.__cause__ is not None:
                        cause = cause.__cause__
                    if isinstance(cause, ApplicationError):
                        failure = cause
                    elif isinstance(cause, ValueError):
                        failure = ApplicationError(ErrorCode.INVALID_INPUT, str(cause))
                    elif isinstance(cause, PermissionError):
                        failure = ApplicationError(ErrorCode.AUTHORIZATION, "Authorization failed.")
                    elif isinstance(cause, FileNotFoundError):
                        failure = ApplicationError(
                            ErrorCode.NOT_FOUND, "Required local resource not found."
                        )
                    elif isinstance(cause, (TimeoutError, ConnectionError)):
                        failure = ApplicationError(
                            ErrorCode.UPSTREAM, "Upstream request failed.", retryable=True
                        )
                    else:
                        logging.getLogger(__name__).exception("Tool failure; trace_id=%s", trace_id)
                        failure = ApplicationError(
                            ErrorCode.INTERNAL, "Internal error. Inspect the trace log."
                        )
                    payload = {"error": failure.response()}

            output_text = serialized(payload)
            input_tokens = count_tokens(input_text)
            output_tokens = count_tokens(output_text)
            trace = {
                "trace_id": trace_id,
                "tool": name,
                "status": "error" if error_type else "success",
                "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                "metrics": measurement_values,
                "token_usage": {
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "total_tokens": input_tokens + output_tokens,
                    "encoding": encoding,
                    "method": method,
                    "is_estimate": True,
                    "scope": "arguments_and_response_json_excluding_trace",
                },
            }
            if self.api_version == "v2" and current().settings.response_detail == "compact":
                response = {**payload, "trace_id": trace_id}
            else:
                response = {**payload, "trace": trace}
            store.audit(
                "mcp_tool_completed",
                job_id=arguments.get("job_id"),
                **trace,
                input_bytes=len(input_text.encode("utf-8")),
                output_bytes=len(output_text.encode("utf-8")),
                error_type=error_type,
            )
            return CallToolResult(
                content=[TextContent(type="text", text=serialized(response))],
                structuredContent=response,
                isError=error_type is not None,
            )
        finally:
            SCOPED_CANDIDATES.reset(scope_token)
            clients.CURRENT.reset(clients_token)
            metrics.CURRENT.reset(metrics_token)
            store.TRACE_ID.reset(context_token)
