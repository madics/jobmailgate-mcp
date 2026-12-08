import asyncio
import unittest
from unittest.mock import patch

from helpers.sheets import SheetsFixture
from pydantic import ValidationError

from jobmailgate.domain.models import Proposal
from jobmailgate.mcp_server import create_server


class Contracts(SheetsFixture, unittest.TestCase):
    def test_input_bounds_and_actual_effect_annotations(self):
        async def exercise():
            server = create_server("v2")
            tools = {tool.name: tool for tool in await server.list_tools()}
            self.assertEqual(
                tools["search_jobs"].inputSchema["properties"]["mode"]["enum"],
                ["updates", "reconcile", "cached"],
            )
            self.assertEqual(tools["list_jobs"].inputSchema["properties"]["limit"]["maximum"], 100)
            self.assertTrue(all(t.annotations is not None for t in tools.values()))
            self.assertFalse(tools["read_new_approved_messages"].annotations.readOnlyHint)
            self.assertTrue(tools["get_run_status"].annotations.readOnlyHint)
            with patch("jobmailgate.runs.search_jobs") as search:
                result = await server.call_tool("search_jobs", {"job_ids": [], "mode": "typo"})
                self.assertTrue(result.isError)
                search.assert_not_called()

        asyncio.run(exercise())

    def test_v2_output_schema_preserves_compact_payload(self):
        async def exercise():
            server = create_server("v2")
            tools = {tool.name: tool for tool in await server.list_tools()}
            self.assertTrue(all(tool.outputSchema is not None for tool in tools.values()))
            result = await server.call_tool("list_jobs", {})
            self.assertFalse(result.isError, result.structuredContent)
            self.assertNotIn("url", result.structuredContent["jobs"][0])

        asyncio.run(exercise())

    def test_v1_v2_expose_distinct_interfaces(self):
        async def exercise():
            v1 = {tool.name for tool in await create_server("v1").list_tools()}
            v2 = {tool.name for tool in await create_server("v2").list_tools()}
            self.assertEqual(len(v1), 14)
            self.assertEqual(len(v2), 17)
            self.assertIn("propose_excel_changes", v1)
            self.assertNotIn("propose_excel_changes", v2)
            self.assertTrue({"propose_changes", "get_run_status"} <= v2)

        asyncio.run(exercise())

    def test_v2_rejects_unknown_fields_before_side_effects(self):
        async def exercise():
            server = create_server("v2")
            with patch("jobmailgate.batch.create") as create:
                for args in [
                    {"job_id": self.job["id"], "proposal": {"job_status": "closed", "typo": 1}},
                    {"job_id": self.job["id"], "proposal": {"job_status": "closed"}, "typo": 1},
                ]:
                    result = await server.call_tool("propose_changes", args)
                    self.assertTrue(result.isError)
                    self.assertEqual(result.structuredContent["error"]["code"], "invalid_input")
                create.assert_not_called()

        asyncio.run(exercise())

    def test_v2_status_only_proposal_records_decision(self):
        async def exercise():
            server = create_server("v2")
            result = await server.call_tool(
                "propose_changes",
                {
                    "job_id": self.job["id"],
                    "proposal": {
                        "job_status": "4 Odbili me",
                        "decision": {
                            "note": "Explicit user classification",
                            "urls": ["https://example.test/job"],
                        },
                    },
                },
            )
            self.assertFalse(result.isError, result.structuredContent)
            result = await server.call_tool(
                "apply_changes", {"proposal_ids": [result.structuredContent["proposal_id"]]}
            )
            self.assertFalse(result.isError, result.structuredContent)
            self.assertEqual(result.structuredContent["results"][0]["state"], "applied")

        asyncio.run(exercise())

    def test_v2_sanitizes_unexpected_failures(self):
        async def exercise():
            with patch(
                "jobmailgate.batch.apply_changes",
                side_effect=RuntimeError("sensitive internal detail"),
            ):
                result = await create_server("v2").call_tool(
                    "apply_changes", {"proposal_ids": ["one"]}
                )
            self.assertTrue(result.isError)
            self.assertNotIn("sensitive internal detail", str(result.structuredContent))
            self.assertEqual(result.structuredContent["error"]["code"], "internal_error")

        asyncio.run(exercise())

    def test_v2_sanitizes_post_write_verification_failure(self):
        async def exercise():
            server = create_server("v2")
            prepared = await server.call_tool(
                "propose_changes",
                {"job_id": self.job["id"], "proposal": {"job_status": "4 Odbili me"}},
            )
            with (
                self.assertLogs("jobmailgate.adapters.sheets_writer", level="ERROR") as logs,
                patch(
                    "jobmailgate.adapters.sheets_writer.verify_presentation",
                    side_effect=RuntimeError("private verification detail"),
                ),
            ):
                result = await server.call_tool(
                    "apply_changes", {"proposal_ids": [prepared.structuredContent["proposal_id"]]}
                )
            self.assertFalse(result.isError, result.structuredContent)
            self.assertEqual(result.structuredContent["results"][0]["state"], "uncertain")
            self.assertNotIn("private verification detail", str(result.structuredContent))
            self.assertIn("private verification detail", "\n".join(logs.output))
            self.assertEqual(len(self.api.batches), 1)

        asyncio.run(exercise())

    def test_dates_and_duplicates_are_validated(self):
        with self.assertRaises(ValidationError):
            Proposal(cases=[{"id": "a", "applied_date": "not a date"}])
        with self.assertRaises(ValidationError):
            Proposal(cases=[{"id": "a"}, {"id": "a"}])
