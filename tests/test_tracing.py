import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from jobmailgate import config, store
from jobmailgate.tracing import TracedFastMCP, serialized, token_counter


class Tracing(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.log = Path(self.temporary.name)
        self.log_patch = patch.object(config, "LOG", self.log)
        self.log_patch.start()
        self.server = TracedFastMCP("Tracing test")

        @self.server.tool()
        async def echo(text: str) -> dict:
            await asyncio.sleep(0)
            store.audit("test_echo")
            return {"text": text, "raw_html": "<p>Prijava — sadržaj</p>"}

    def tearDown(self):
        self.log_patch.stop()
        self.temporary.cleanup()

    def events(self):
        return [
            json.loads(line)
            for line in (self.log / "audit.jsonl").read_text(encoding="utf-8").splitlines()
        ]

    async def test_response_and_audit_share_token_counts_and_trace_id(self):
        arguments = {"text": "Ćirilica: Преглед <|endoftext|>"}
        response = await self.server.call_tool("echo", arguments)
        self.assertFalse(response.isError)
        payload = json.loads(response.content[0].text)
        self.assertEqual(payload, response.structuredContent)
        trace = payload.pop("trace")
        count_tokens, encoding, method = token_counter()
        usage = trace["token_usage"]
        self.assertEqual(usage["input_tokens"], count_tokens(serialized(arguments)))
        self.assertEqual(usage["output_tokens"], count_tokens(serialized(payload)))
        self.assertEqual(usage["total_tokens"], usage["input_tokens"] + usage["output_tokens"])
        self.assertEqual(usage["encoding"], encoding)
        self.assertEqual(usage["method"], method)
        self.assertTrue(usage["is_estimate"])
        events = self.events()
        self.assertEqual(
            [event["event"] for event in events],
            ["mcp_tool_started", "test_echo", "mcp_tool_completed"],
        )
        self.assertTrue(all(event["trace_id"] == trace["trace_id"] for event in events))
        self.assertEqual(events[-1]["token_usage"], usage)
        self.assertNotIn("raw_html", events[-1])
        self.assertIsNone(store.TRACE_ID.get())

    async def test_validation_failure_and_unknown_tool_have_visible_error_trace(self):
        for name, arguments in [("echo", {"text": {}}), ("unknown_tool", {})]:
            response = await self.server.call_tool(name, arguments)
            self.assertTrue(response.isError)
            data = json.loads(response.content[0].text)
            self.assertEqual(data["trace"]["status"], "error")
            self.assertGreater(data["trace"]["token_usage"]["output_tokens"], 0)
        self.assertNotIn("test_echo", [event["event"] for event in self.events()])
        self.assertEqual(
            len([event for event in self.events() if event["event"] == "mcp_tool_completed"]), 2
        )

    async def test_explicit_authorization_error_wins_over_cause(self):
        from jobmailgate.domain.errors import AuthorizationError

        self.server.api_version = "v2"

        @self.server.tool()
        async def revoked() -> dict:
            try:
                raise RuntimeError("secret provider detail")
            except RuntimeError as exc:
                raise AuthorizationError("Authorization failed.") from exc

        response = await self.server.call_tool("revoked", {})
        self.assertEqual(response.structuredContent["error"]["code"], "authorization")
        self.assertNotIn("secret provider detail", str(response.structuredContent))

    async def test_concurrent_tool_calls_keep_separate_trace_contexts(self):
        results = await asyncio.gather(
            self.server.call_tool("echo", {"text": "first"}),
            self.server.call_tool("echo", {"text": "second"}),
        )
        trace_ids = {result.structuredContent["trace"]["trace_id"] for result in results}
        self.assertEqual(len(trace_ids), 2)
        for trace_id in trace_ids:
            events = [event["event"] for event in self.events() if event["trace_id"] == trace_id]
            self.assertEqual(events, ["mcp_tool_started", "test_echo", "mcp_tool_completed"])
        self.assertIsNone(store.TRACE_ID.get())

    async def test_missing_tokenizer_falls_back_without_breaking_tool(self):
        token_counter.cache_clear()
        try:
            with patch("jobmailgate.tracing.tiktoken.get_encoding", side_effect=OSError("offline")):
                response = await self.server.call_tool("echo", {"text": "Преглед"})
            self.assertFalse(response.isError)
            usage = response.structuredContent["trace"]["token_usage"]
            self.assertEqual(usage["method"], "utf8_bytes_div_4")
            self.assertIsNone(usage["encoding"])
            self.assertTrue(usage["is_estimate"])
            self.assertGreater(usage["output_tokens"], 0)
        finally:
            token_counter.cache_clear()


if __name__ == "__main__":
    unittest.main()
