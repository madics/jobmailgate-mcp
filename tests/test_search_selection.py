import unittest
from unittest.mock import patch

from helpers.gmail import AgentFixture

from jobmailgate import gmail, runs


class SearchSelection(AgentFixture, unittest.TestCase):
    def test_filters_one_catalog_snapshot_before_gmail_access(self):
        rows = [
            {**self.jobs[0], "id": f"job-{index}", "status": "" if index < 126 else "Closed"}
            for index in range(411)
        ]
        with (
            patch("jobmailgate.workbook.refresh", return_value=(rows, [])) as refresh,
            patch.object(gmail, "service", side_effect=AssertionError("Gmail was called")),
        ):
            run = runs.stage_search(exclude_statuses=["Closed"])
            refresh.assert_called_once()
        self.assertEqual(run["catalog_count"], 411)
        self.assertEqual(run["selected_count"], 126)
        self.assertEqual(run["excluded_count"], 285)
        self.assertEqual(run["state"], "queued")
        status = runs.status(run["run_id"])
        self.assertEqual(
            [item["job_id"] for item in status["results"]], [row["id"] for row in rows[:126]]
        )

    def test_empty_and_exact_status_filters(self):
        rows = [{**self.jobs[0], "status": ""}, self.jobs[1]]
        with (
            patch("jobmailgate.workbook.refresh", return_value=(rows, [])),
            patch.object(gmail, "service", side_effect=AssertionError("Gmail was called")),
        ):
            empty = runs.stage_search(include_statuses=[""], exclude_statuses=[""])
            self.assertEqual(empty["state"], "completed")
            self.assertEqual(runs.status(empty["run_id"])["results"], [])
            self.assertEqual(runs.stage_search(include_statuses=["3 cekam"])["selected_count"], 0)
            self.assertEqual(
                runs.stage_search(job_ids=[rows[1]["id"]], include_statuses=[""])["selected_count"],
                0,
            )
