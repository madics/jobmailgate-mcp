import unittest

from jobmailgate import header_search, matching


class HeaderSearch(unittest.TestCase):
    def setUp(self):
        self.job = {
            "id": "j1",
            "company": "Argo 34",
            "title": "Full Stack AI Engineer",
            "url": "https://linkedin.com/jobs/view/4408937870/",
        }

    def test_queries_target_headers_and_never_search_unscoped_role(self):
        queries = header_search.queries(self.job, "2025-01-01")
        self.assertIn('subject:"Full Stack AI Engineer" from:"Argo 34" after:2025/01/01', queries)
        self.assertIn('subject:"4408937870" after:2025/01/01', queries)
        self.assertTrue(all("subject:" in q or "from:" in q or "to:" in q for q in queries))
        self.assertNotIn('"Full Stack AI Engineer"', queries)

    def test_metadata_excludes_snippet_and_accidental_bodies(self):
        raw = {
            "id": "m1",
            "threadId": "t1",
            "snippet": "secret body",
            "labelIds": ["INBOX"],
            "payload": {
                "headers": [
                    {"name": "Subject", "value": "Update"},
                    {"name": "X-Secret", "value": "do not include"},
                ],
                "body": {"data": "secret body"},
            },
        }
        result = header_search.metadata(raw)
        self.assertNotIn("snippet", result)
        self.assertNotIn("body", str(result).lower())
        self.assertEqual(result["headers"], [{"name": "Subject", "value": "Update"}])

    def test_geographic_qualifier_does_not_hide_pwc_headers(self):
        job = dict(self.job, company="PwC Serbia", title="AI Architect")
        planned = header_search.queries(job)
        self.assertIn('subject:"PwC"', planned)
        self.assertIn('from:"PwC"', planned)
        self.assertIn('to:"PwC"', planned)
        self.assertIn('subject:"PwC Serbia"', planned)
        verdict, signals = header_search.classify(
            job,
            {
                "headers": [
                    {"name": "From", "value": "PwC Recruitment <careers@pwc.com>"},
                    {"name": "Subject", "value": "Your AI Architect application at PwC"},
                ]
            },
            [job],
        )
        self.assertEqual(verdict, "matched")
        self.assertEqual(signals["company_alias"], "PwC")

    def test_multiword_brand_is_not_reduced_to_first_word(self):
        for name in ("Field Materials", "Brainbase Labs", "The Agency Fund", "Code Compass"):
            self.assertEqual(header_search.company_names({"company": name}), [name])
            first = name.split()[0]
            self.assertNotIn(f'from:"{first}"', header_search.queries(dict(self.job, company=name)))

    def test_legal_and_location_qualifiers_are_removed_without_generic_scope(self):
        self.assertEqual(
            header_search.company_names({"company": "Acme GmbH Serbia"}),
            ["Acme GmbH Serbia", "Acme GmbH", "Acme"],
        )
        self.assertEqual(
            header_search.company_names({"company": "Yettel.Srbija"}), ["Yettel.Srbija", "Yettel"]
        )
        self.assertEqual(
            header_search.company_names({"company": "Software Serbia"}), ["Software Serbia"]
        )
        self.assertEqual(
            header_search.company_names({"company": "ProCredit Bank a.d. Belgrade"}),
            ["ProCredit Bank a.d. Belgrade", "ProCredit Bank a.d", "ProCredit Bank"],
        )
        self.assertEqual(
            header_search.company_names({"company": "Acme d.o.o. Serbia"}),
            ["Acme d.o.o. Serbia", "Acme d.o.o", "Acme"],
        )

    def test_alias_queries_remain_escaped_and_date_bounded(self):
        job = dict(self.job, company='Acme" OR from:private Serbia')
        planned = header_search.queries(job, "2026-01-01")
        self.assertTrue(all(q.endswith(" after:2026/01/01") for q in planned))
        self.assertFalse(any("from:private" in q for q in planned))
        self.assertNotIn('from:"private" after:2026/01/01', planned)

    def test_corporate_sender_and_subject_are_used(self):
        msg = {
            "id": "m1",
            "thread_id": "t1",
            "headers": [
                {"name": "From", "value": "Recruiter <jobs@argo34.com>"},
                {"name": "Subject", "value": "Full Stack AI Engineer"},
            ],
        }
        result, signals = header_search.classify(self.job, msg, [self.job])
        self.assertEqual(result, "matched")
        self.assertTrue(signals["company"])
        self.assertTrue(signals["role"])

    def test_role_alone_is_excluded_and_thread_can_be_reviewed(self):
        msg = {
            "thread_id": "t1",
            "headers": [{"name": "Subject", "value": "Full Stack AI Engineer"}],
        }
        self.assertEqual(header_search.classify(self.job, msg, [self.job])[0], "excluded")
        self.assertEqual(header_search.classify(self.job, msg, [self.job], ["t1"])[0], "matched")

    def test_same_title_across_distinct_ads_is_ambiguous(self):
        other = dict(self.job, id="j2", url="https://linkedin.com/jobs/view/5555555555/")
        msg = {
            "thread_id": "t1",
            "headers": [
                {"name": "From", "value": "jobs@argo34.com"},
                {"name": "Subject", "value": "Full Stack AI Engineer"},
            ],
        }
        self.assertEqual(header_search.classify(self.job, msg, [self.job, other])[0], "ambiguous")

    def test_promotion_subject_excluded(self):
        msg = {
            "thread_id": "t1",
            "headers": [
                {"name": "From", "value": "jobs@argo34.com"},
                {"name": "Subject", "value": "Recommended jobs: Full Stack AI Engineer"},
            ],
        }
        self.assertEqual(header_search.classify(self.job, msg, [self.job])[0], "excluded")

    def test_discovery_never_requests_full_messages_or_exposes_snippets(self):
        calls = []

        class Request:
            def __init__(self, result):
                self.result = result

            def execute(self):
                return self.result

        class Users:
            def messages(self):
                return self

            def threads(self):
                return self

            def list(self, **kwargs):
                calls.append(("list", kwargs))
                return Request({"messages": [{"id": "m1"}]})

            def get(self, **kwargs):
                calls.append(("get", kwargs))
                self_test.assertEqual(kwargs["format"], "metadata")
                self_test.assertEqual(kwargs["metadataHeaders"], header_search.HEADERS)
                return Request(
                    {
                        "id": "m1",
                        "threadId": "t1",
                        "snippet": "private body",
                        "payload": {
                            "headers": [
                                {"name": "From", "value": "jobs@argo34.com"},
                                {"name": "Subject", "value": "Full Stack AI Engineer"},
                            ],
                            "body": {"data": "private body"},
                        },
                    }
                )

        self_test = self
        result = header_search.discover(Users(), self.job, [self.job])
        self.assertEqual(len(result["candidates"]), 1)
        self.assertNotIn("private body", str(result))
        self.assertEqual(sum(kind == "get" for kind, _ in calls), 1)

    def test_low_confidence_header_remains_available_for_agent(self):
        class Request:
            def __init__(self, result):
                self.result = result

            def execute(self):
                return self.result

        class Users:
            def messages(self):
                return self

            def list(self, **kwargs):
                return Request({"messages": [{"id": "m1"}]})

            def get(self, **kwargs):
                return Request(
                    {
                        "id": "m1",
                        "threadId": "t1",
                        "payload": {
                            "headers": [
                                {"name": "From", "value": "jobs@argo34.com"},
                                {
                                    "name": "Subject",
                                    "value": "Recommended jobs: Full Stack AI Engineer",
                                },
                            ]
                        },
                    }
                )

        result = header_search.discover(Users(), self.job, [self.job])
        self.assertEqual(result["low_confidence_count"], 1)
        self.assertEqual(result["candidates"][0]["classification"], "low_confidence")

    def test_linkedin_application_footer_is_removed_from_clean_body(self):
        message = {
            "bodies": [
                {
                    "mimeType": "text/plain",
                    "text": "Your application was sent to Provectus\nJunior AI/ML Engineer\n"
                    "Applied on September 22, 2026\n"
                    "Now, take these next steps for more success\n"
                    "View similar jobs you may be interested in\nAnother job at another company",
                }
            ]
        }
        result = matching.body_text(message, self.job)
        self.assertIn("Applied on September 22, 2026", result)
        self.assertNotIn("Another job at another company", result)


if __name__ == "__main__":
    unittest.main()
