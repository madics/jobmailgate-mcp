import asyncio
import base64
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook, load_workbook

from jobmailgate import config, gmail, matching, proposals, store, ui, workbook


class Workflow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.book = root / "jobs.xlsx"
        wb = Workbook()
        ws = wb.active
        ws.append(
            [
                "Firma",
                "Naslov oglasa ili rola",
                "Direktan link",
                "Status",
                "Opis oglasa",
                "Napomena",
            ]
        )
        ws.append(["Acme", "Engineer", "https://example.test/1", "3 Cekam", "", ""])
        wb.save(self.book)
        self.patches = [
            patch.object(config, "BACKEND", "xlsx"),
            patch.object(config, "WORKBOOK", self.book),
            patch.object(config, "STATE", root / "state"),
            patch.object(config, "LOG", root / "log"),
        ]
        for p in self.patches:
            p.start()
        self.job = workbook.refresh()[0][0]
        self.msg = {
            "id": "m1",
            "thread_id": "t1",
            "internal_date": "1700000000000",
            "headers": [{"name": "Subject", "value": "<script>alert(1)</script>"}],
            "bodies": [{"mimeType": "text/plain", "text": "Secret content"}],
            "attachments": [],
        }
        with store.connection(write=True) as con:
            con.execute(
                "INSERT INTO messages VALUES(?,?,?,?,?,?)",
                (self.job["id"], "m1", "t1", "pending", None, json.dumps(self.msg)),
            )

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()

    def test_pending_never_sent_to_agent(self):
        with patch.object(gmail, "service", side_effect=AssertionError("must not access Gmail")):
            self.assertEqual(gmail.approved(self.job["id"]), [])

    def test_human_review_and_escaped_content(self):
        client = ui.app.test_client()
        headers = {"Host": "127.0.0.1:8765"}
        self.assertEqual(client.get("/", headers=headers).status_code, 403)
        response = client.get("/?key=" + ui.key, headers=headers)
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(b"<script>alert(1)</script>", response.data)
        self.assertEqual(
            client.post("/review", headers=headers, data={"job_id": self.job["id"]}).status_code,
            403,
        )
        response = client.post(
            "/review",
            headers=headers,
            data={
                "key": ui.key,
                "job_id": self.job["id"],
                "action_m1": "approve",
                "new_m1": "First application",
            },
        )
        self.assertEqual(response.status_code, 302)
        with store.connection() as con:
            row = con.execute("SELECT state,case_id FROM messages").fetchone()
            self.assertEqual(row["state"], "approved")
            self.assertIsNotNone(row["case_id"])

    def approved_case(self):
        with store.connection(write=True) as con:
            con.execute(
                "INSERT INTO cases VALUES(?,?,?,?)", ("case1", self.job["id"], "First", store.now())
            )
            con.execute("UPDATE messages SET state='approved',case_id='case1'")
        return {
            "job_status": "1 U toku",
            "cases": [
                {
                    "id": "case1",
                    "applied_date": "2024-01-01",
                    "status": "1 U toku",
                    "sources": ["m1"],
                    "stages": [
                        {
                            "number": 1,
                            "assigned_date": "2024-01-02",
                            "description": "HR interview",
                            "sources": ["m1"],
                        }
                    ],
                }
            ],
        }

    def test_proposal_requires_confirmation_and_backup(self):
        payload = self.approved_case()
        pid = proposals.create(self.job["id"], payload)
        wb = load_workbook(self.book)
        self.assertNotIn("Prijave", wb.sheetnames)
        wb.close()
        backup = Path(proposals.apply(pid))
        self.assertTrue(backup.exists())
        wb = load_workbook(self.book)
        self.assertEqual(wb.active.cell(2, 4).value, "1 U toku")
        self.assertEqual(wb["Prijave"].cell(2, 1).value, "case1")
        self.assertEqual(wb["Faza 1"].cell(2, 6).value, "HR interview")
        wb.close()

    def test_proposal_rejects_unapproved_sources_and_stale_workbook(self):
        payload = self.approved_case()
        payload["cases"][0]["sources"] = ["other"]
        with self.assertRaises(ValueError):
            proposals.create(self.job["id"], payload)
        payload["cases"][0]["sources"] = ["m1"]
        pid = proposals.create(self.job["id"], payload)
        wb = load_workbook(self.book)
        wb.active.cell(2, 4).value = "changed elsewhere"
        wb.save(self.book)
        wb.close()
        with self.assertRaises(ValueError):
            proposals.apply(pid)
        wb = load_workbook(self.book)
        self.assertNotIn("Prijave", wb.sheetnames)
        wb.close()

    def test_extract_attachments_without_attachment_content(self):
        data = base64.urlsafe_b64encode(b"hello").decode().rstrip("=")
        msg = gmail.message_data(
            {
                "id": "1",
                "threadId": "t",
                "payload": {
                    "parts": [
                        {"mimeType": "text/plain", "body": {"data": data}},
                        {
                            "mimeType": "application/pdf",
                            "filename": "cv.pdf",
                            "body": {"attachmentId": "secret", "size": 12},
                        },
                    ]
                },
            }
        )
        self.assertEqual(msg["bodies"][0]["text"], "hello")
        self.assertNotIn("attachmentId", msg["attachments"][0])

    def test_external_text_part_is_body_not_downloadable_attachment(self):
        body = base64.urlsafe_b64encode("Zdravo".encode()).decode().rstrip("=")
        raw = {
            "id": "m",
            "payload": {
                "parts": [
                    {"mimeType": "text/plain", "body": {"attachmentId": "body-part"}},
                    {
                        "mimeType": "application/pdf",
                        "filename": "cv.pdf",
                        "body": {"attachmentId": "file-part"},
                    },
                ]
            },
        }
        with_part = gmail.message_data(
            raw,
            lambda mid, aid: (
                body if aid == "body-part" else self.fail("file should not be fetched")
            ),
        )
        self.assertEqual(with_part["bodies"][0]["text"], "Zdravo")
        self.assertEqual(with_part["attachments"][0]["filename"], "cv.pdf")

    def test_changed_job_can_be_reconciled_only_by_human(self):
        payload = self.approved_case()
        old_id = self.job["id"]
        wb = load_workbook(self.book)
        wb.active.cell(2, 2).value = "Senior Engineer"
        wb.save(self.book)
        wb.close()
        current, inactive = workbook.refresh()
        self.assertEqual(inactive[0]["id"], old_id)
        self.assertNotEqual(current[0]["id"], old_id)
        workbook.reconcile(old_id, current[0]["id"])
        self.assertEqual(workbook.refresh()[0][0]["id"], old_id)
        self.assertEqual(proposals.validate(old_id, payload)["title"], "Senior Engineer")

    def test_failed_search_never_advances_success_checkpoint(self):
        class FakeRequest:
            def execute(self):
                raise RuntimeError("network failure")

        class FakeApi:
            def users(self):
                return self

            def messages(self):
                return self

            def list(self, **kwargs):
                return FakeRequest()

        with patch.object(gmail, "service", return_value=FakeApi()):
            with self.assertRaises(RuntimeError):
                gmail.search(self.job["id"])
        with store.connection() as con:
            self.assertIsNone(
                con.execute(
                    "SELECT completed_at FROM scans WHERE job_id=?", (self.job["id"],)
                ).fetchone()
            )

    def test_unknown_email_cannot_be_attached_as_evidence(self):
        payload = self.approved_case()
        payload["cases"][0]["stages"][0]["sources"] = ["unapproved"]
        with self.assertRaises(ValueError):
            proposals.create(self.job["id"], payload)

    def test_search_paginates_deduplicates_and_returns_only_headers(self):
        raw = {
            "id": "new",
            "threadId": "new-thread",
            "internalDate": "1700000000000",
            "labelIds": ["INBOX"],
            "payload": {
                "headers": [
                    {"name": "From", "value": "jobs@acme.com"},
                    {"name": "Subject", "value": "Engineer"},
                ],
                "mimeType": "text/plain",
                "body": {"data": base64.urlsafe_b64encode(b"private body").decode()},
            },
        }

        class Request:
            def __init__(self, value):
                self.value = value

            def execute(self):
                return self.value

        class Api:
            gets = 0

            def users(self):
                return self

            def messages(self):
                return self

            def list(self, **kw):
                return Request(
                    {
                        "messages": [{"id": "new"}],
                        **({"nextPageToken": "page2"} if not kw["pageToken"] else {}),
                    }
                )

            def get(self, **kw):
                self.gets += 1
                return Request(raw)

        api = Api()
        with patch.object(gmail, "service", return_value=api):
            result = gmail.search(self.job["id"])
        self.assertEqual(result["new_candidates"], 1)
        self.assertNotIn("private body", str(result))
        self.assertEqual(api.gets, 1)
        with store.connection() as con:
            row = con.execute(
                "SELECT classification FROM header_candidates WHERE message_id='new'"
            ).fetchone()
            self.assertEqual(row["classification"], "matched")
            self.assertIsNotNone(con.execute("SELECT completed_at FROM scans").fetchone())

    def test_role_company_and_ad_evidence_are_separated(self):
        job = {
            "id": "one",
            "company": "Acme",
            "title": "Software Engineer",
            "url": "https://linkedin.com/jobs/view/1234567890/",
        }
        other = {
            "id": "two",
            "company": "Acme",
            "title": "Software Engineer",
            "url": "https://linkedin.com/jobs/view/2234567890/",
        }

        def msg(text):
            return {"headers": [], "bodies": [{"mimeType": "text/plain", "text": text}]}

        self.assertEqual(
            matching.classify(job, msg("Software Engineer newsletter"), [job, other])[0], "excluded"
        )
        self.assertEqual(
            matching.classify(job, msg("Acme unrelated announcement"), [job, other])[0], "ambiguous"
        )
        self.assertEqual(
            matching.classify(job, msg("Acme Software Engineer"), [job, other])[0], "ambiguous"
        )
        self.assertEqual(
            matching.classify(job, msg("Acme Software Engineer 1234567890"), [job, other])[0],
            "matched",
        )
        self.assertEqual(
            matching.classify(job, msg("Acme Software Engineer 2234567890"), [job, other])[0],
            "ambiguous",
        )

    def test_recommended_jobs_and_html_do_not_supply_matching_evidence(self):
        job = {
            "id": "one",
            "company": "Acme",
            "title": "Software Engineer",
            "url": "https://linkedin.com/jobs/view/1234567890/",
        }
        message = {
            "headers": [{"name": "From", "value": "Acme <recruiter@acme.test>"}],
            "bodies": [
                {
                    "mimeType": "text/html",
                    "text": "<html><style>.x{color:red}</style><body><p>Thank you for your application.</p>"
                    '<div class="recommended-jobs"><a href="https://linkedin.com/jobs/view/1234567890/">Software Engineer</a></div>'
                    '<a href="https://linkedin.com/jobs/view/2234567890/">Other Software Engineer</a></body></html>',
                }
            ],
        }
        original = json.dumps(message)
        text = matching.body_text(message, job)
        self.assertIn("Thank you for your application.", text)
        self.assertNotIn("Software Engineer", text)
        self.assertNotIn("http", text)
        self.assertNotIn("<", text)
        self.assertEqual(matching.classify(job, message, [job])[0], "ambiguous")
        self.assertEqual(json.dumps(message), original)

    def test_plaintext_promotional_footer_and_linked_other_jobs_are_ignored(self):
        job = {
            "id": "one",
            "company": "Acme",
            "title": "Software Engineer",
            "url": "https://linkedin.com/jobs/view/1234567890/",
        }
        message = {
            "headers": [{"name": "From", "value": "Acme"}],
            "bodies": [
                {
                    "mimeType": "text/plain",
                    "text": "Your application is received.\nRecommended jobs for you\nSoftware Engineer https://linkedin.com/jobs/view/1234567890/",
                }
            ],
        }
        self.assertEqual(matching.body_text(message, job), "Your application is received.")
        self.assertEqual(matching.classify(job, message, [job])[0], "ambiguous")

    def test_job_digest_subject_does_not_count_as_a_job_application(self):
        job = {
            "id": "one",
            "company": "Acme",
            "title": "Software Engineer",
            "url": "https://linkedin.com/jobs/view/1234567890/",
        }
        message = {
            "headers": [{"name": "Subject", "value": "Recommended jobs: Acme Software Engineer"}],
            "bodies": [
                {
                    "mimeType": "text/plain",
                    "text": "Recommended jobs for you\nAcme Software Engineer",
                }
            ],
        }
        self.assertEqual(matching.classify(job, message, [job])[0], "excluded")

    def test_primary_job_link_can_still_identify_an_ad(self):
        job = {
            "id": "one",
            "company": "Acme",
            "title": "Software Engineer",
            "url": "https://linkedin.com/jobs/view/1234567890/",
        }
        message = {
            "headers": [],
            "bodies": [
                {
                    "mimeType": "text/html",
                    "text": '<p>Application update</p><a href="https://linkedin.com/jobs/view/1234567890/">View your application</a>',
                }
            ],
        }
        self.assertEqual(matching.classify(job, message, [job])[0], "matched")
        self.assertNotIn("https://", matching.body_text(message, job))

    def test_review_renders_one_selected_ad_and_no_raw_html(self):
        wb = load_workbook(self.book)
        wb.active.append(["Other Company", "Other Role", "https://example.test/2", "", "", ""])
        wb.save(self.book)
        wb.close()
        second = workbook.refresh()[0][1]
        other_message = {
            "id": "m2",
            "thread_id": "t2",
            "internal_date": "1700000000001",
            "headers": [{"name": "Subject", "value": "Other application"}],
            "bodies": [
                {
                    "mimeType": "text/html",
                    "text": '<p>Relevant message</p><div class="recommended-jobs">Ad for a different role</div>',
                }
            ],
            "attachments": [],
        }
        with store.connection(write=True) as con:
            con.execute(
                "INSERT INTO messages VALUES(?,?,?,?,?,?)",
                (second["id"], "m2", "t2", "pending", None, json.dumps(other_message)),
            )
        client = ui.app.test_client()
        first = client.get(
            "/?key=" + ui.key + "&job_id=" + self.job["id"], headers={"Host": "127.0.0.1:8765"}
        )
        second_page = client.get(
            "/?key=" + ui.key + "&job_id=" + second["id"] + "&show_excluded=1",
            headers={"Host": "127.0.0.1:8765"},
        )
        self.assertEqual(first.data.count(b"<article>"), 1)
        self.assertNotIn(b"Other application", first.data)
        self.assertEqual(second_page.data.count(b"<article>"), 1)
        self.assertIn(b"Relevant message", second_page.data)
        self.assertNotIn(b"Ad for a different role", second_page.data)
        self.assertNotIn(b"&lt;div", second_page.data)

    def test_existing_pending_is_reassessed_without_changing_approval(self):
        with store.connection(write=True) as con:
            con.execute(
                "INSERT INTO cases VALUES(?,?,?,?)", ("case1", self.job["id"], "First", store.now())
            )
            con.execute(
                "INSERT INTO messages VALUES(?,?,?,?,?,?)",
                (self.job["id"], "approved", "thread", "approved", "case1", json.dumps(self.msg)),
            )
        counts = gmail.assess_pending(self.job, [self.job])
        self.assertEqual(counts["excluded"], 1)
        with store.connection() as con:
            self.assertEqual(
                con.execute("SELECT state FROM messages WHERE message_id='approved'").fetchone()[
                    "state"
                ],
                "approved",
            )
            self.assertEqual(
                con.execute(
                    "SELECT classification FROM candidate_assessments WHERE message_id='m1'"
                ).fetchone()["classification"],
                "excluded",
            )

    def test_review_hides_unsearched_jobs_and_collapses_legacy_mismatches(self):
        wb = load_workbook(self.book)
        wb.active.append(["Other Company", "Other Role", "https://example.test/2", "", "", ""])
        wb.save(self.book)
        wb.close()
        gmail.assess_pending(self.job, workbook.refresh()[0])
        response = ui.app.test_client().get("/?key=" + ui.key, headers={"Host": "127.0.0.1:8765"})
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(b"Other Company", response.data)
        self.assertIn("1 ranijih kandidata bez utvrđene veze".encode(), response.data)

    def test_legacy_token_is_reused_from_shared_auth_directory(self):
        root = Path(self.tmp.name)
        auth = root / "auth"
        config.STATE.mkdir(parents=True, exist_ok=True)
        (config.STATE / "token.json").write_text('{"placeholder": true}', encoding="utf-8")

        class Credentials:
            expired = False
            valid = True

        with (
            patch.object(config, "AUTH", auth),
            patch(
                "google.oauth2.credentials.Credentials.from_authorized_user_file",
                return_value=Credentials(),
            ) as load,
            patch("googleapiclient.discovery.build", return_value=object()),
        ):
            gmail.service()
        self.assertTrue((auth / "token.json").exists())
        self.assertEqual(load.call_args.args[0], str(auth / "token.json"))

    def test_new_delivery_does_not_repeat_previously_returned_email(self):
        self.approved_case()
        raw = {
            "id": "m1",
            "threadId": "t1",
            "internalDate": "1700000000000",
            "payload": {
                "mimeType": "text/plain",
                "body": {"data": base64.urlsafe_b64encode(b"hello").decode()},
            },
        }

        class Request:
            def execute(self):
                return raw

        class Api:
            def users(self):
                return self

            def messages(self):
                return self

            def get(self, **kwargs):
                return Request()

        with patch.object(gmail, "service", return_value=Api()):
            first = gmail.approved(self.job["id"], new_only=True)
            self.assertEqual(len(first), 1)
            self.assertEqual(first[0]["clean_body"], "hello")
            self.assertEqual(first[0]["bodies"][0]["text"], "hello")
            self.assertEqual(gmail.approved(self.job["id"], new_only=True), [])
            self.assertEqual(len(gmail.approved(self.job["id"])), 1)
        with store.connection() as con:
            self.assertIsNotNone(
                con.execute("SELECT delivered_at FROM deliveries").fetchone()["delivered_at"]
            )

    def test_mcp_stdio_lists_tools_and_workbook(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        async def exercise():
            env = dict(
                os.environ,
                JOB_STATUS_BACKEND="xlsx",
                JOB_STATUS_WORKBOOK=str(self.book),
                JOB_STATUS_STATE=str(config.STATE),
                JOB_STATUS_LOG=str(config.LOG),
            )
            params = StdioServerParameters(command=sys.executable, args=["server.py"], env=env)
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    toolset = await session.list_tools()
                    self.assertIn(
                        "read_new_approved_messages", [tool.name for tool in toolset.tools]
                    )
                    result = await session.call_tool("list_jobs", {})
                    self.assertFalse(result.isError)
                    self.assertIn("Acme", result.content[0].text)
                    response = json.loads(result.content[0].text)
                    trace = response.pop("trace")
                    self.assertEqual(trace, result.structuredContent["trace"])
                    self.assertEqual(trace["tool"], "list_jobs")
                    self.assertGreater(trace["token_usage"]["output_tokens"], 0)
                    self.assertTrue(trace["token_usage"]["is_estimate"])
                    events = [
                        json.loads(line)
                        for line in (config.LOG / "audit.jsonl")
                        .read_text(encoding="utf-8")
                        .splitlines()
                    ]
                    completed = [
                        event for event in events if event["event"] == "mcp_tool_completed"
                    ][-1]
                    self.assertEqual(completed["trace_id"], trace["trace_id"])
                    self.assertEqual(completed["token_usage"], trace["token_usage"])
                    filtered = await session.call_tool(
                        "list_jobs", {"companies": ["Missing company"]}
                    )
                    self.assertFalse(filtered.isError)
                    self.assertEqual(filtered.structuredContent["total"], 0)
                    self.assertEqual(filtered.structuredContent["jobs"], [])
                    invalid_view = await session.call_tool(
                        "read_candidate_messages",
                        {"job_id": self.job["id"], "message_ids": ["m1"], "view": "invalid"},
                    )
                    self.assertTrue(invalid_view.isError)
                    self.assertEqual(invalid_view.structuredContent["trace"]["status"], "error")

        asyncio.run(exercise())

    def test_workbook_copy_preserves_existing_data_during_update(self):
        from openpyxl.styles import Font

        fixture = load_workbook(self.book)
        fixture.active["E2"] = "=1+2"
        fixture.active["D2"].font = Font(bold=True, color="008000")
        fixture.active.column_dimensions["B"].width = 42
        fixture.save(self.book)
        fixture.close()
        copy = Path(self.tmp.name) / "fixture-copy.xlsx"
        shutil.copy2(self.book, copy)
        with (
            patch.object(config, "WORKBOOK", copy),
            patch.object(config, "STATE", Path(self.tmp.name) / "real-state"),
        ):
            before = load_workbook(copy, read_only=True, data_only=False)
            old_rows = list(before.worksheets[0].values)
            before.close()
            selected = workbook.refresh()[0][0]
            with store.connection(write=True) as con:
                con.execute(
                    "INSERT INTO cases VALUES(?,?,?,?)",
                    ("case-real", selected["id"], "sample", store.now()),
                )
                con.execute(
                    "INSERT INTO messages VALUES(?,?,?,?,?,?)",
                    (
                        selected["id"],
                        "mail-real",
                        "thread-real",
                        "approved",
                        "case-real",
                        json.dumps(self.msg),
                    ),
                )
            payload = {
                "cases": [
                    {
                        "id": "case-real",
                        "status": "1 U toku",
                        "sources": ["mail-real"],
                        "stages": [
                            {
                                "number": 1,
                                "assigned_date": "2026-01-01",
                                "description": "Intervju",
                                "sources": ["mail-real"],
                            }
                        ],
                    }
                ]
            }
            pid = proposals.create(selected["id"], payload)
            proposals.apply(pid)
            after = load_workbook(copy, read_only=True, data_only=False)
            self.assertEqual(old_rows, list(after.worksheets[0].values))
            self.assertIn("Prijave", after.sheetnames)
            self.assertIn("Faza 1", after.sheetnames)
            after.close()
            styled = load_workbook(copy)
            self.assertTrue(styled.active["D2"].font.bold)
            self.assertEqual(styled.active["D2"].font.color.rgb, "00008000")
            self.assertEqual(styled.active.column_dimensions["B"].width, 42)
            styled.close()


if __name__ == "__main__":
    unittest.main()
