import json
import logging
import math
import time
import uuid
from functools import lru_cache

import tiktoken
from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult, TextContent

from . import store, metrics, clients


def serialized(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


@lru_cache(maxsize=1)
def token_counter():
    try:
        encoding = tiktoken.get_encoding('o200k_base')
        return lambda text: len(encoding.encode_ordinary(text)), 'o200k_base', 'tiktoken'
    except Exception:
        logging.getLogger(__name__).warning('Tokenizer unavailable; using UTF-8 byte estimate.')
        return lambda text: math.ceil(len(text.encode('utf-8')) / 4), None, 'utf8_bytes_div_4'


class TracedFastMCP(FastMCP):
    async def call_tool(self, name, arguments):
        trace_id = uuid.uuid4().hex
        context_token = store.TRACE_ID.set(trace_id)
        measurement_values = {}
        metrics_token = metrics.CURRENT.set(measurement_values)
        clients_token = clients.CURRENT.set({})
        started = time.perf_counter()
        try:
            store.audit('mcp_tool_started', tool=name, job_id=arguments.get('job_id'))
            count_tokens, encoding, method = token_counter()
            input_text = serialized(arguments)
            error_type = None
            try:
                result = await super().call_tool(name, arguments)
                if isinstance(result, tuple) and isinstance(result[1], dict):
                    payload = result[1]
                elif isinstance(result, dict):
                    payload = result
                elif isinstance(result, list) and len(result) == 1 and isinstance(result[0], TextContent):
                    payload = json.loads(result[0].text)
                else:
                    raise TypeError('Traced tools must return structured dictionaries.')
                if not isinstance(payload, dict):
                    raise TypeError('Traced tools must return structured dictionaries.')
            except Exception as error:
                error_type = type(error).__name__
                payload = {'error': str(error)}

            output_text = serialized(payload)
            input_tokens = count_tokens(input_text)
            output_tokens = count_tokens(output_text)
            trace = {
                'trace_id': trace_id,
                'tool': name,
                'status': 'error' if error_type else 'success',
                'duration_ms': round((time.perf_counter() - started) * 1000, 2),
                'metrics': measurement_values,
                'token_usage': {
                    'input_tokens': input_tokens,
                    'output_tokens': output_tokens,
                    'total_tokens': input_tokens + output_tokens,
                    'encoding': encoding,
                    'method': method,
                    'is_estimate': True,
                    'scope': 'arguments_and_response_json_excluding_trace',
                },
            }
            response = {**payload, 'trace': trace}
            store.audit('mcp_tool_completed', job_id=arguments.get('job_id'), **trace,
                        input_bytes=len(input_text.encode('utf-8')),
                        output_bytes=len(output_text.encode('utf-8')), error_type=error_type)
            return CallToolResult(
                content=[TextContent(type='text', text=serialized(response))],
                structuredContent=response,
                isError=error_type is not None,
            )
        finally:
            clients.CURRENT.reset(clients_token)
            metrics.CURRENT.reset(metrics_token)
            store.TRACE_ID.reset(context_token)
