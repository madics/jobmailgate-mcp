import asyncio
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from helpers.gmail import AgentFixture, FakeRequest

from jobmailgate import agent_flow, mail_cache, runs
from jobmailgate.adapters.scan_repository import ScanRepository
from jobmailgate.mcp_server import create_server
from jobmailgate.runtime import current


class Incremental(AgentFixture, unittest.TestCase):
    def test_shared_query_cache_expires_before_old_results_escape_overlap(self):
        timestamp = datetime(2025, 1, 1, tzinfo=timezone.utc)
        search = agent_flow.search

        def delayed(*args, **kwargs):
            nonlocal timestamp
            outcome = search(*args, **kwargs)
            timestamp += timedelta(minutes=6)
            return outcome

        with (
            replace(current(), clock=lambda: timestamp).scope(),
            patch.object(agent_flow, "search", side_effect=delayed),
        ):
            result = runs.search_jobs([job["id"] for job in self.jobs])
        self.assertTrue(all(row["state"] == "discovered" for row in result["results"]))
        shared = [
            args["q"]
            for name, args in self.api.calls
            if name == "list" and args["q"].startswith('subject:"Acme"')
        ]
        self.assertEqual(len(shared), 2)

    def test_explicit_window_preserves_older_work_and_does_not_advance_cursor(self):
        job = self.jobs[0]["id"]
        key = runs.scan_key(self.jobs[0])
        runs.search_jobs([job])
        before = ScanRepository().checkpoint(key)
        forced = runs.search_jobs([job], since="2023-11-14T23:13:20.000001+01:00")
        self.assertEqual(forced["results"][0]["analysis_candidates"], 0)
        self.assertEqual(ScanRepository().checkpoint(key), before)
        with patch("jobmailgate.gmail.service", side_effect=AssertionError("network")):
            filtered = runs.search_jobs([job], mode="cached", since="2023-11-14T22:13:20.001Z")
            restored = runs.search_jobs([job], mode="cached")
        self.assertEqual(filtered["results"][0]["analysis_candidates"], 0)
        self.assertEqual(restored["results"][0]["analysis_candidates"], 1)

    def test_v2_full_window_serializes_without_a_lower_bound(self):
        async def exercise():
            server = create_server()
            result = await server.call_tool("search_jobs", {"job_ids": [self.jobs[0]["id"]]})
            self.assertFalse(result.isError, result.structuredContent)
            data = result.structuredContent
            self.assertIsNone(data["results"][0]["scan_window"]["since"])
            status = await server.call_tool("get_run_status", {"run_id": data["run_id"]})
            self.assertFalse(status.isError, status.structuredContent)
            self.assertEqual(status.structuredContent["results"], data["results"])

        asyncio.run(exercise())

    def test_v2_cannot_read_headers_or_messages_from_a_different_authorization(self):
        job_id = self.jobs[0]["id"]
        with patch.object(mail_cache, "account_key", return_value="first"):
            first = runs.search_jobs([job_id])

        async def exercise():
            server = create_server()
            result = await server.call_tool("list_header_candidates", {"job_id": job_id})
            self.assertFalse(result.isError)
            self.assertEqual(result.structuredContent["candidates"], [])
            for args in (
                {"job_id": job_id, "message_ids": ["m1"]},
                {"job_id": job_id, "message_ids": ["m1"], "run_id": first["run_id"]},
            ):
                result = await server.call_tool("read_candidate_messages", args)
                self.assertTrue(result.isError)

        self.api.calls.clear()
        with patch.object(mail_cache, "account_key", return_value="second"):
            asyncio.run(exercise())
        self.assertEqual(self.api.calls, [])

    def test_successful_baseline_then_overlap_preserves_unfinished(self):
        job_id = self.jobs[0]["id"]
        first = runs.search_jobs([job_id])
        self.assertEqual(first["results"][0]["analysis_candidates"], 1)
        self.assertEqual(first["results"][0]["new_candidates"], 1)
        self.assertEqual(first["results"][0]["scan_window"]["kind"], "full")
        key = runs.scan_key(self.jobs[0])
        checkpoint = ScanRepository().checkpoint(key)
        self.assertIsNotNone(checkpoint)
        self.api.calls.clear()
        second = runs.search_jobs([job_id])
        self.assertEqual(second["results"][0]["analysis_candidates"], 1)
        self.assertEqual(second["results"][0]["new_candidates"], 0)
        self.assertEqual(second["results"][0]["carried_unfinished"], 1)
        self.assertEqual(second["results"][0]["scan_window"]["kind"], "incremental")
        self.assertTrue(
            any("after:" in call[1]["q"] for call in self.api.calls if call[0] == "list")
        )
        self.assertEqual(ScanRepository().candidate_ids(key), {"m1"})

    def test_failed_discovery_does_not_advance_checkpoint(self):
        job_id = self.jobs[0]["id"]
        key = runs.scan_key(self.jobs[0])
        with patch.object(self.api, "list", side_effect=OSError("offline")):
            result = runs.search_jobs([job_id])
        self.assertEqual(result["results"][0]["state"], "error")
        self.assertIsNone(ScanRepository().checkpoint(key))

    def test_failure_on_later_page_does_not_advance_checkpoint(self):
        job_id = self.jobs[0]["id"]
        key = runs.scan_key(self.jobs[0])

        def page(**kwargs):
            if kwargs.get("pageToken"):
                raise OSError("later page failed")
            return FakeRequest({"messages": [{"id": "m1"}], "nextPageToken": "next"})

        with patch.object(self.api, "list", side_effect=page):
            result = runs.search_jobs([job_id])
        self.assertEqual(result["results"][0]["state"], "error")
        self.assertIsNone(ScanRepository().checkpoint(key))
        self.assertEqual(ScanRepository().candidate_ids(key), set())

    def test_concurrent_scans_keep_one_monotonic_checkpoint(self):
        job_id = self.jobs[0]["id"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: runs.search_jobs([job_id]), range(2)))
        self.assertEqual([r["results"][0]["state"] for r in results], ["discovered", "discovered"])
        key = runs.scan_key(self.jobs[0])
        self.assertEqual(ScanRepository().candidate_ids(key), {"m1"})
        self.assertIsNotNone(ScanRepository().checkpoint(key))
