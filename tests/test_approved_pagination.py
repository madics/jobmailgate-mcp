import asyncio
import json
import unittest
from unittest.mock import patch

from helpers.gmail import AgentFixture

from jobmailgate import mail_cache, runs, store
from jobmailgate.mcp_server import create_server


class ApprovedPaginationTests(AgentFixture, unittest.TestCase):
    def test_delivery_does_not_skip_the_next_message(self):
        job = self.jobs[0]["id"]
        with store.connection(write=True) as con:
            con.executemany(
                "INSERT INTO messages(job_id,message_id,thread_id,state,case_id,snapshot) VALUES(?,?,?,?,?,?)",
                [
                    (job, mid, "", "approved", "case", json.dumps({"internal_date": 1700000000000}))
                    for mid in ("m1", "m2", "m3")
                ],
            )
            con.executemany(
                "INSERT INTO candidate_provenance(source_id,account,job_id,message_id,discovered_at,header) "
                "VALUES(?,?,?,?,?,?)",
                [
                    (runs.source_identity(), mail_cache.account_key(), job, mid, store.now(), "{}")
                    for mid in ("m1", "m2", "m3")
                ],
            )

        def body(_api, mid, _decode):
            return {"id": mid, "internal_date": "1700000000000", "headers": [], "bodies": []}

        async def exercise():
            server = create_server()
            arguments = {"job_id": job, "limit": 1}
            for mid in ("m1", "m2", "m3"):
                result = await server.call_tool("read_new_approved_messages", arguments)
                self.assertFalse(result.isError, result.structuredContent)
                self.assertEqual([m["id"] for m in result.structuredContent["messages"]], [mid])
                arguments["cursor"] = result.structuredContent["next_cursor"]
                with store.connection() as con:
                    self.assertEqual(
                        [
                            row[0]
                            for row in con.execute(
                                "SELECT message_id FROM deliveries ORDER BY message_id"
                            )
                        ],
                        ["m" + str(i) for i in range(1, int(mid[-1]) + 1)],
                    )
            self.assertIsNone(arguments["cursor"])

        with patch("jobmailgate.mail_cache.body", side_effect=body):
            asyncio.run(exercise())
