import asyncio
import json
import unittest
from unittest.mock import patch

from helpers.gmail import AgentFixture

from jobmailgate import config, store
from jobmailgate.application.diagnostics import doctor
from jobmailgate.mcp_server import create_server


class DiagnosticsTests(AgentFixture, unittest.TestCase):
    def test_trace_only_exposes_completed_call_metadata(self):
        async def exercise():
            server = create_server()
            outcome = await server.call_tool("get_workspace_status", {})
            trace_id = outcome.structuredContent["trace"]["trace_id"]
            store.audit("candidate_read", trace_id=trace_id, message="private message")
            response = await server.call_tool("get_diagnostics", {"trace_id": trace_id})
            self.assertFalse(response.isError)
            self.assertEqual(response.structuredContent["call"]["trace_id"], trace_id)
            self.assertNotIn("private message", json.dumps(response.structuredContent))
            invalid = await server.call_tool("get_diagnostics", {"trace_id": "../token.json"})
            self.assertTrue(invalid.isError)

        asyncio.run(exercise())

    def test_doctor_only_contacts_gmail_when_online(self):
        with patch("jobmailgate.gmail.service") as service:
            offline = doctor(False)
            service.assert_not_called()
            self.assertEqual(offline["checks"]["database"], "ok")
            self.assertEqual(offline["checks"]["document"], "ok")
            online = doctor(True)
            service.assert_called_once_with(persist_credentials=False)
            service.return_value.users.return_value.getProfile.assert_called_once_with(
                userId="me", fields="historyId"
            )
            self.assertEqual(online["checks"]["gmail_access"], "ok")

    def test_doctor_does_not_create_missing_database(self):
        empty_state = config.STATE / "missing"
        with patch.object(config, "STATE", empty_state):
            self.assertEqual(doctor(False)["checks"]["database"], "not_initialized")
        self.assertFalse(empty_state.exists())
