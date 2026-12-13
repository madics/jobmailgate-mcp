"""Reproduce discovery cardinalities with synthetic Gmail and local state."""

import json
import unittest
from unittest.mock import patch

from helpers.gmail import AgentFixture, FakeRequest, FakeUsers

from jobmailgate import gmail, runs, store
from jobmailgate.application import batch_review, discovery, search_worker


class Mailbox(FakeUsers):
    def __init__(self, available):
        super().__init__()
        self.available = available

    def list(self, **kwargs):
        self.calls.append(("list", kwargs))
        return FakeRequest({"messages": [{"id": f"mail{index:02}"} for index in self.available]})

    def get(self, **kwargs):
        raw = super().get(**kwargs).execute()
        index = int(kwargs["id"][4:])
        raw["id"] = kwargs["id"]
        raw["internalDate"] = str(1700000000000 + index if index >= 76 else 1699999000000 + index)
        return FakeRequest(raw)


class ScopedWorkload(AgentFixture, unittest.TestCase):
    def test_catalog_of_413_filters_and_never_falls_back_to_full(self):
        entries = [
            {**self.jobs[0], "id": f"job-{i}", "status": "Open" if i < 102 else "Closed"}
            for i in range(413)
        ]
        with (
            patch("jobmailgate.workbook.refresh", return_value=(entries, [])),
            patch.object(gmail, "service", side_effect=AssertionError("Gmail must stay idle")),
        ):
            started = discovery.stage_search(include_statuses=["Open"], allow_full_scan=False)
            search_worker._execute(started["run_id"])
        self.assertEqual((started["catalog_count"], started["selected_count"]), (413, 102))
        search = runs.status(started["run_id"])
        self.assertEqual(search["search_progress"]["skipped"], 102)
        self.assertEqual(search["metrics"].get("gmail_query_requests", 0), 0)

    def test_window_selects_five_of_eighty_one_including_interrupted_evidence(self):
        job_id = self.jobs[0]["id"]
        with (
            patch.object(store, "now", return_value="2023-11-14T22:18:20+00:00"),
            patch.object(gmail, "service", return_value=Mailbox([])),
        ):
            runs.search_jobs([job_id])

        earlier = discovery.stage_search([job_id], since="2023-11-14T21:00:00Z")
        with patch.object(gmail, "service", return_value=Mailbox(range(81))):
            discovery.execute_search(
                earlier["run_id"],
                self.jobs,
                [job_id],
                "updates",
                "2023-11-14T21:00:00Z",
                "auto",
                {},
                durable=True,
            )
        discovery.repository.set_work_state(earlier["run_id"], "interrupted")
        provider = Mailbox(range(80))
        fresh = discovery.stage_search([job_id], allow_full_scan=False)
        with patch.object(gmail, "service", return_value=provider):
            search_worker._execute(fresh["run_id"])
        run_id = fresh["run_id"]
        broad = batch_review.review_batch(run_id, limit=100)["candidates"]
        first = batch_review.review_batch(
            run_id, limit=2, candidate_scope="window_unfinished", view="compact"
        )
        second = batch_review.review_batch(
            run_id,
            cursor=first["next_cursor"],
            limit=3,
            candidate_scope="window_unfinished",
            view="compact",
        )
        recent = first["candidates"] + second["candidates"]
        self.assertEqual(len(broad), 81)
        self.assertEqual(
            {entry["message_id"] for entry in recent}, {f"mail{i:02}" for i in range(76, 81)}
        )
        self.assertTrue(
            all(entry["inclusion_reason"] == "previously_discovered" for entry in recent)
        )
        self.assertIsNone(second["next_cursor"])
        self.assertLess(len(json.dumps(recent)), len(json.dumps(broad)))
