import asyncio
import unittest
from copy import deepcopy

from helpers.gmail import AgentFixture

from jobmailgate import config, runs, store
from jobmailgate.mcp_server import create_server


def case_item(job_id, request_id):
    application = {"id": "new-application", "applied_date": "2023-11-14", "sources": ["m1"]}
    return {
        "request_id": request_id,
        "job_id": job_id,
        "message_ids": ["m1"],
        "assignments": [
            {"case_key": "new-application", "label": "Application", "message_ids": ["m1"]}
        ],
        "facts": {"cases": [application]},
        "changes": {"cases": [dict(application)]},
    }


class BatchPreparationTests(AgentFixture, unittest.TestCase):
    def test_prepare_does_not_write_and_failed_item_rolls_back(self):
        jobs = [j["id"] for j in self.jobs]
        run = runs.search_jobs(jobs)["run_id"]
        before = config.WORKBOOK.read_bytes()
        good = case_item(jobs[0], "good")
        bad = case_item(jobs[1], "bad")
        bad["facts"]["cases"][0]["applied_date"] = "2023-11-13"

        async def exercise():
            server = create_server()
            for job in jobs:
                read = await server.call_tool(
                    "read_candidate_messages",
                    {
                        "job_id": job,
                        "message_ids": ["m1"],
                        "run_id": run,
                    },
                )
                self.assertFalse(read.isError, read.structuredContent)
            response = await server.call_tool(
                "prepare_analysis_batch",
                {
                    "run_id": run,
                    "items": [good, bad],
                },
            )
            self.assertFalse(response.isError, response.structuredContent)
            ok, failed = response.structuredContent["results"]
            self.assertEqual((ok["state"], failed["state"]), ("prepared", "error"))
            retry = await server.call_tool(
                "prepare_analysis_batch", {"run_id": run, "items": [good]}
            )
            same = retry.structuredContent["results"][0]
            self.assertTrue(same["reused"])
            for key in ("analysis_id", "proposal_id", "case_ids"):
                self.assertEqual(same[key], ok[key])
            changed = deepcopy(good)
            changed["note"] = "Changed content"
            conflict = await server.call_tool(
                "prepare_analysis_batch", {"run_id": run, "items": [changed]}
            )
            self.assertEqual(conflict.structuredContent["results"][0]["error"]["code"], "conflict")

        asyncio.run(exercise())
        self.assertEqual(config.WORKBOOK.read_bytes(), before)
        with store.connection() as con:
            for table in ("cases", "agent_assignments", "proposals", "analysis_plans"):
                self.assertEqual(
                    [row[0] for row in con.execute(f"SELECT job_id FROM {table}")], jobs[:1]
                )

    def test_no_change_checks_evidence_and_completes(self):
        job = self.jobs[0]["id"]
        run = runs.search_jobs([job])["run_id"]
        item = {
            "request_id": "irrelevant",
            "job_id": job,
            "message_ids": ["m1"],
            "facts": {"irrelevant": [{"message_id": "m1", "reason": "Unrelated role"}]},
        }
        response = asyncio.run(
            create_server().call_tool("prepare_analysis_batch", {"run_id": run, "items": [item]})
        )
        self.assertFalse(response.isError, response.structuredContent)
        self.assertEqual(response.structuredContent["results"][0]["state"], "completed")
        self.assertEqual(runs.status(run)["results"][0]["state"], "completed")
