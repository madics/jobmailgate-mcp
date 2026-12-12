import unittest

from googleapiclient.errors import HttpError
from httplib2 import Response

from jobmailgate import metrics
from jobmailgate.adapters import header_search

BOUNDARY = 1_700_000_000_123
JOBS = [
    {"id": "a", "company": "Acme", "title": "Software Engineer", "url": "", "status": "", "row": 2},
    {"id": "b", "company": "Acme", "title": "Platform Engineer", "url": "", "status": "", "row": 3},
]


class FakeGmail:
    def __init__(self, reject_groups=False):
        self.reject_groups = reject_groups
        self.clauses = {
            clause: (
                ["software"]
                if "Software Engineer" in clause
                else ["platform"]
                if "Platform Engineer" in clause
                else ["shared", "too-old"]
            )
            for job in JOBS
            for clause in header_search.queries(job, since_ms=BOUNDARY)
        }

    def messages(self):
        return self

    def threads(self):
        return self

    def list(self, *, q, pageToken, **_):
        query = q.removesuffix(" -in:drafts")
        if query.startswith("{"):
            if self.reject_groups:
                raise HttpError(Response({"status": "414"}), b"")
            ids = list(
                dict.fromkeys(
                    mid
                    for clause, matches in self.clauses.items()
                    if f"({clause})" in query
                    for mid in matches
                )
            )
        else:
            ids = self.clauses[query]
        offset = int(pageToken or 0)
        result = {"messages": [{"id": mid} for mid in ids[offset : offset + 1]]}
        if offset + 1 < len(ids):
            result["nextPageToken"] = str(offset + 1)
        return Request(result)

    def get(self, *, id, format, **_):
        if format == "minimal":
            return Request({"messages": [{"id": "thread-message", "labelIds": ["INBOX"]}]})
        return Request(
            {
                "id": id,
                "threadId": "existing" if id == "thread-message" else id,
                "internalDate": str(BOUNDARY - 1 if id == "too-old" else BOUNDARY),
                "payload": {
                    "headers": [
                        {"name": "From", "value": "jobs@acme.example"},
                        {"name": "Subject", "value": id},
                    ]
                },
                "labelIds": ["INBOX"],
            }
        )


class Request:
    def __init__(self, result):
        self.result = result

    def execute(self):
        return self.result


def exercise(*, grouped, reject_groups=False):
    provider = FakeGmail(reject_groups=reject_groups)
    cache, threads = {}, {}
    candidates = {}
    with metrics.collect() as measured:
        for job in JOBS:
            output = header_search.discover(
                provider,
                job,
                JOBS,
                ["existing"] if job["id"] == "a" else [],
                query_cache=cache,
                thread_cache=threads,
                since_ms=BOUNDARY,
                audiences=header_search.query_audiences(JOBS) if grouped else None,
            )
            candidates[job["id"]] = {item["metadata"]["id"]: item for item in output["candidates"]}
    return candidates, measured


class GroupedDiscovery(unittest.TestCase):
    def test_grouped_queries_keep_job_scope_and_reduce_calls(self):
        expected, baseline = exercise(grouped=False)
        actual, grouped = exercise(grouped=True)
        self.assertEqual(actual, expected)
        self.assertEqual(set(actual["a"]), {"software", "shared", "thread-message"})
        self.assertEqual(set(actual["b"]), {"platform", "shared"})
        self.assertLess(grouped["gmail_query_requests"], baseline["gmail_query_requests"])
        self.assertEqual(grouped["gmail_headers_considered"], baseline["gmail_headers_considered"])
        self.assertEqual(grouped["gmail_thread_requests"], baseline["gmail_thread_requests"])

    def test_rejected_union_falls_back_to_individual_queries(self):
        expected, _ = exercise(grouped=False)
        actual, grouped = exercise(grouped=True, reject_groups=True)
        self.assertEqual(actual, expected)
        self.assertEqual(grouped["gmail_group_fallbacks"], 1)
