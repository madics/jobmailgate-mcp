import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook

import server
from jobmailgate import agent_flow, catalog, config, gmail, presentation


class OptimizedResponses(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        root = Path(self.temporary.name)
        book = root / "jobs.xlsx"
        workbook = Workbook()
        workbook.active.append(["Firma", "Naslov oglasa ili rola", "Link", "Status"])
        workbook.active.append(
            [
                "Huspy",
                "Backend Engineer",
                "https://example.com/jobs/1234567890?tracking=long",
                "3 Cekam",
            ]
        )
        workbook.active.append(
            ["Huspy", "Backend Engineer", "https://example.com/jobs/2234567890", None]
        )
        workbook.active.append(
            ["Acme", "Platform Engineer", "https://example.com/jobs/3234567890", None]
        )
        workbook.active.append(
            ["Other", "Engineer", "https://example.com/jobs/4234567890", "4 Odbili me"]
        )
        workbook.save(book)
        workbook.close()
        self.patches = [
            patch.object(config, "BACKEND", "xlsx"),
            patch.object(config, "WORKBOOK", book),
            patch.object(config, "STATE", root / "state"),
        ]
        for current_patch in self.patches:
            current_patch.start()
        self.message = {
            "id": "message1",
            "thread_id": "thread1",
            "internal_date": "1700000000000",
            "case_id": "case1",
            "label_ids": ["INBOX"],
            "headers": [
                {"name": "Subject", "value": "Application received"},
                {"name": "References", "value": "<previous-message>"},
                {"name": "DKIM-Signature", "value": "technical-signature"},
            ],
            "bodies": [
                {"mimeType": "text/html", "text": "<p>Original and a link</p>"},
                {"mimeType": "text/plain", "text": "Original and a link"},
            ],
            "clean_body": "Confirmation\n\nComplete retained text without truncation.",
            "attachments": [{"filename": "task.pdf", "size": 123}],
        }

    def tearDown(self):
        for current_patch in reversed(self.patches):
            current_patch.stop()
        self.temporary.cleanup()

    def test_company_filters_apply_before_pagination_and_urls_are_opt_in(self):
        result = catalog.list_jobs(companies=[" huspy "], limit=1)
        self.assertEqual(result["total"], 2)
        self.assertEqual(len(result["jobs"]), 1)
        self.assertEqual(result["next_offset"], 1)
        self.assertNotIn("url", result["jobs"][0])
        second = catalog.list_jobs(
            companies=["HUSPY"], offset=result["next_offset"], limit=1, include_urls=True
        )
        self.assertNotEqual(result["jobs"][0]["id"], second["jobs"][0]["id"])
        self.assertTrue(second["jobs"][0]["url"].startswith("https://"))
        self.assertIsNone(second["next_offset"])

    def test_multiple_companies_blank_status_and_title_are_combined(self):
        result = catalog.list_jobs(companies=["Huspy", "Acme"], status="")
        self.assertEqual(result["total"], 2)
        self.assertEqual({job["company"] for job in result["jobs"]}, {"Huspy", "Acme"})
        filtered = catalog.list_jobs(companies=["Huspy", "Acme"], status="", title="BACKEND")
        self.assertEqual(filtered["total"], 1)
        self.assertEqual(filtered["jobs"][0]["company"], "Huspy")
        exact_status = catalog.list_jobs(status="3 cekam")
        self.assertEqual(exact_status["total"], 1)

    def test_default_page_is_bounded_and_inactive_identities_are_opt_in(self):
        jobs = [
            {
                "company": "Acme",
                "title": "Engineer",
                "status": "",
                "id": str(number),
                "url": "https://example.com",
            }
            for number in range(150)
        ]
        with patch("jobmailgate.catalog.workbook.refresh", return_value=(jobs, jobs)):
            result = catalog.list_jobs()
            self.assertEqual(len(result["jobs"]), 50)
            self.assertEqual(result["next_offset"], 50)
            self.assertEqual(result["inactive_identities"], [])
            self.assertEqual(result["inactive_identities_count"], 150)
            included = catalog.list_jobs(include_inactive=True, limit=10, offset=10)
            self.assertEqual(len(included["inactive_identities"]), 10)
            self.assertEqual(included["inactive_next_offset"], 20)

    def test_bad_filters_are_rejected_before_reading_workbook(self):
        with patch(
            "jobmailgate.catalog.workbook.refresh", side_effect=AssertionError("must not read")
        ):
            for arguments in (
                {"companies": []},
                {"companies": "Huspy"},
                {"companies": [""]},
                {"limit": 101},
                {"offset": -1},
                {"limit": True},
                {"status": False},
            ):
                with self.assertRaises(ValueError):
                    catalog.list_jobs(**arguments)

    def test_clean_view_preserves_sources_text_and_attachment_metadata(self):
        response = {"warning": "Untrusted", "messages": [self.message]}
        before = copy.deepcopy(response)
        clean = presentation.message_response(response)
        message = clean["messages"][0]
        self.assertNotIn("bodies", message)
        self.assertNotIn("technical-signature", str(message))
        self.assertEqual(message["clean_body"], self.message["clean_body"])
        self.assertEqual(message["case_id"], "case1")
        self.assertEqual(message["attachments"], self.message["attachments"])
        self.assertEqual(message["headers"][-1]["name"], "References")
        self.assertTrue(clean["original_available"])
        full = presentation.message_response(response, "full")
        self.assertEqual(full["messages"], before["messages"])
        self.assertEqual(response, before)

    def test_empty_clean_view_flags_original_for_review(self):
        self.message["clean_body"] = ""
        result = presentation.message_response({"messages": [self.message]})
        self.assertTrue(result["messages"][0]["original_body_requires_review"])

    def test_every_read_tool_supports_clean_default_and_explicit_full(self):
        with (
            patch.object(agent_flow, "read_candidates", return_value={"messages": [self.message]}),
            patch.object(gmail, "approved", return_value=[self.message]),
        ):
            for function, arguments in (
                (server.read_candidate_messages, {"job_id": "job1", "message_ids": ["message1"]}),
                (server.read_approved_messages, {"job_id": "job1"}),
                (server.read_new_approved_messages, {"job_id": "job1"}),
            ):
                self.assertNotIn("bodies", function(**arguments)["messages"][0])
                self.assertEqual(
                    function(**arguments, view="full")["messages"][0]["bodies"],
                    self.message["bodies"],
                )

    def test_invalid_view_is_rejected_before_gmail_access(self):
        with (
            patch.object(
                agent_flow, "read_candidates", side_effect=AssertionError("must not read")
            ),
            patch.object(gmail, "approved", side_effect=AssertionError("must not read")),
        ):
            with self.assertRaises(ValueError):
                server.read_candidate_messages("job1", ["message1"], view="invalid")
            with self.assertRaises(ValueError):
                server.read_approved_messages("job1", view="invalid")
            with self.assertRaises(ValueError):
                server.read_new_approved_messages("job1", view="invalid")


if __name__ == "__main__":
    unittest.main()
