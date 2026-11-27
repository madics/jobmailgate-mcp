import base64
import tempfile
from pathlib import Path
from unittest.mock import patch

from openpyxl import Workbook

from jobmailgate import config, gmail, workbook


class FakeRequest:
    def __init__(self, data):
        self.data = data

    def execute(self):
        return self.data


class FakeUsers:
    def __init__(self):
        self.calls = []

    def users(self):
        return self

    def messages(self):
        return self

    def threads(self):
        return self

    def list(self, **kwargs):
        self.calls.append(("list", kwargs))
        return FakeRequest({"messages": [{"id": "m1"}]})

    def get(self, **kwargs):
        self.calls.append(("get", kwargs))
        raw = {
            "id": "m1",
            "threadId": "t1",
            "internalDate": "1700000000000",
            "labelIds": ["INBOX"],
            "snippet": "SHOULD_NOT_BE_IN_HEADERS",
            "payload": {
                "headers": [
                    {"name": "From", "value": "jobs@acme.com"},
                    {"name": "Subject", "value": "Software Engineer"},
                ]
            },
        }
        if kwargs.get("format") == "full":
            raw["payload"].update(
                {
                    "mimeType": "text/plain",
                    "body": {
                        "data": base64.urlsafe_b64encode(b"Full application message").decode()
                    },
                }
            )
        return FakeRequest(raw)


class AgentFixture:
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        book = root / "jobs.xlsx"
        wb = Workbook()
        wb.active.append(["Firma", "Naslov oglasa ili rola", "Direktan link", "Status"])
        wb.active.append(
            ["Acme", "Software Engineer", "https://example.com/jobs/1234567890", "3 Cekam"]
        )
        wb.active.append(
            ["Acme", "Platform Engineer", "https://example.com/jobs/2234567890", "3 Cekam"]
        )
        wb.save(book)
        self.patches = [
            patch.object(config, "BACKEND", "xlsx"),
            patch.object(config, "WORKBOOK", book),
            patch.object(config, "STATE", root / "state"),
            patch.object(config, "LOG", root / "log"),
            patch.object(config, "START_DATE", ""),
        ]
        for p in self.patches:
            p.start()
        self.jobs = workbook.refresh()[0]
        self.api = FakeUsers()
        self.service = patch.object(gmail, "service", return_value=self.api)
        self.service.start()

    def tearDown(self):
        self.service.stop()
        for p in reversed(self.patches):
            p.stop()
        self.tmp.cleanup()
