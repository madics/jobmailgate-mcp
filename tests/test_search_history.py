import unittest
from unittest.mock import patch

from helpers.gmail import AgentFixture

from jobmailgate import gmail, mail_cache, runs
from jobmailgate.application import discovery, search_worker


class SearchHistory(AgentFixture, unittest.TestCase):
    def test_strict_preview_seed_and_backfill(self):
        job = self.jobs[0]
        key = discovery.scan_key(job)
        with patch.object(gmail, "service", side_effect=AssertionError("Unexpected Gmail call")):
            preview = discovery.stage_search([job["id"]], preview=True, allow_full_scan=False)
            self.assertEqual(preview["windows"], {"skipped": 1})
            self.assertNotIn("run_id", preview)
            run = discovery.stage_search([job["id"]], allow_full_scan=False)
            search_worker._execute(run["run_id"])
            progress = runs.status(run["run_id"])["search_progress"]
            self.assertEqual((progress["succeeded"], progress["skipped"]), (0, 1))
        self.assertEqual(discovery.scans.history_gap(key), (True, None))

        seeded = discovery.stage_search(
            [job["id"]],
            since="2023-11-15T00:00:00Z",
            seed_checkpoint=True,
        )
        search_worker._execute(seeded["run_id"])
        checkpoint = discovery.scans.checkpoint(key)
        self.assertIsNotNone(checkpoint)
        self.assertEqual(discovery.scans.history_gap(key), (True, 1700006400000))
        self.assertEqual(runs.status(seeded["run_id"])["results"][0]["analysis_candidates"], 0)

        repair = discovery.stage_search([job["id"]], backfill_history=True)
        search_worker._execute(repair["run_id"])
        result = runs.status(repair["run_id"])["results"][0]
        self.assertEqual(result["scan_window"]["kind"], "backfill")
        self.assertEqual(result["analysis_candidates"], 1)
        self.assertEqual(discovery.scans.history_gap(key), (False, None))
        self.assertEqual(discovery.scans.checkpoint(key), checkpoint)

    def test_explicit_without_seed_keeps_checkpoint_unset(self):
        job = self.jobs[0]
        run = discovery.stage_search([job["id"]], since="2023-11-13T00:00:00Z")
        search_worker._execute(run["run_id"])
        self.assertIsNone(discovery.scans.checkpoint(discovery.scan_key(job)))

    def test_failed_backfill_retains_gap_for_same_scope(self):
        job = self.jobs[0]
        key = discovery.scan_key(job)
        seeded = discovery.stage_search(
            [job["id"]],
            since="2023-11-15T00:00:00Z",
            seed_checkpoint=True,
        )
        search_worker._execute(seeded["run_id"])
        checkpoint = discovery.scans.checkpoint(key)
        repair = discovery.stage_search([job["id"]], backfill_history=True)
        with patch.object(gmail, "service", side_effect=OSError("offline fixture")):
            search_worker._execute(repair["run_id"])
        self.assertEqual(runs.status(repair["run_id"])["search_progress"]["failed"], 1)
        self.assertEqual(discovery.scans.history_gap(key), (True, 1700006400000))
        with patch.object(mail_cache, "account_key", return_value="other-account"):
            with self.assertRaisesRegex(ValueError, "another document or Gmail authorization"):
                search_worker.schedule(repair["run_id"], retry_failed=True)
            self.assertEqual(discovery.scans.history_gap(discovery.scan_key(job)), (False, None))
        discovery.repository.set_work_state(repair["run_id"], "queued", retry_failed=True)
        search_worker._execute(repair["run_id"])
        self.assertEqual(discovery.scans.history_gap(key), (False, None))
        self.assertEqual(discovery.scans.checkpoint(key), checkpoint)
