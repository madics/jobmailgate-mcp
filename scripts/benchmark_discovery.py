"""Compare equivalent incremental and full discovery with synthetic Gmail pages."""

import json
import re
import sys
import time
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

from jobmailgate import runs, store
from jobmailgate.runtime import current


def main() -> None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))
    from helpers.gmail import AgentFixture, FakeRequest

    class Mailbox:
        def __init__(self):
            self.dates = {f"old-{i:03}": 1700000000000 + i for i in range(240)}
            self.metadata_seen: set[str] = set()

        def users(self):
            return self

        def messages(self):
            return self

        def list(self, *, q, pageToken, maxResults, **_):
            boundary = re.search(r"after:(\d+)", q)
            since = int(boundary.group(1)) * 1000 if boundary else 0
            ids = [mid for mid, date in self.dates.items() if date > since]
            offset = int(pageToken or 0)
            following = offset + maxResults
            page = {"messages": [{"id": mid} for mid in ids[offset:following]]}
            if following < len(ids):
                page["nextPageToken"] = str(following)
            return FakeRequest(page)

        def get(self, *, id, format, **_):
            assert format == "metadata"
            self.metadata_seen.add(id)
            return FakeRequest(
                {
                    "id": id,
                    "internalDate": str(self.dates[id]),
                    "payload": {
                        "headers": [
                            {"name": "Subject", "value": "Software Engineer"},
                            {"name": "From", "value": "jobs@acme.test"},
                        ]
                    },
                }
            )

    from unittest.mock import patch

    for cold in (True, False):
        for mode in ("full", "auto"):
            fixture = AgentFixture()
            fixture.setUp()
            try:
                box = Mailbox()
                job = fixture.jobs[0]["id"]
                scan_at = datetime(2024, 1, 2, tzinfo=timezone.utc)
                app = replace(current(), clock=lambda: scan_at)
                with app.scope(), patch("jobmailgate.gmail.service", return_value=box):
                    baseline = runs.search_jobs([job])
                    assert baseline["results"][0]["analysis_candidates"] == 240
                    runs.complete(
                        baseline["run_id"],
                        job,
                        list(box.dates),
                        "no_change",
                        facts_json=json.dumps(
                            {
                                "irrelevant": [
                                    {"message_id": mid, "reason": "Synthetic old notification"}
                                    for mid in box.dates
                                ]
                            }
                        ),
                    )
                    if cold:
                        with store.connection(write=True) as con:
                            con.execute("DELETE FROM mail_cache")
                    box.metadata_seen.clear()
                    box.dates["new"] = int(scan_at.timestamp() * 1000) + 1000
                    started = time.perf_counter()
                    result = runs.search_jobs([job], scan=mode)
                    elapsed = (time.perf_counter() - started) * 1000
                    assert result["results"][0]["analysis_candidates"] == 1, result
                    headers = runs.list_headers(result["run_id"], job)["candidates"]
                    assert [header["metadata"]["id"] for header in headers] == ["new"]
                    print(
                        json.dumps(
                            {
                                "cache": "cold" if cold else "warm",
                                "scan": mode,
                                "elapsed_ms": round(elapsed, 1),
                                "api_calls": sum(
                                    result["metrics"].get(key, 0)
                                    for key in (
                                        "gmail_query_requests",
                                        "gmail_metadata_requests",
                                        "gmail_thread_requests",
                                    )
                                ),
                                "metadata_fetches": len(box.metadata_seen),
                                "decoded_response_bytes": result["metrics"].get(
                                    "decoded_response_bytes", 0
                                ),
                                "headers_considered": result["metrics"]["gmail_headers_considered"],
                            }
                        )
                    )
            finally:
                fixture.tearDown()


if __name__ == "__main__":
    main()
