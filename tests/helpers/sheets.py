"""Contract tests against a stateful Sheets API double; no account or network used."""

import copy
import tempfile
from pathlib import Path
from unittest.mock import patch

from jobmailgate import sheets, store, workbook


def cell(text, **extra):
    return {"userEnteredValue": {"stringValue": text}, **extra}


def document():
    header = ["Firma", "Naslov oglasa ili rola", "Direktan link", "Status", "Opis", "Napomena"]
    fmt = {"backgroundColor": {"red": 0.2}, "textFormat": {"bold": True}}
    return {
        "spreadsheetId": "test-document",
        "properties": {"locale": "sr_RS", "timeZone": "Europe/Belgrade"},
        "sheets": [
            {
                "properties": {
                    "sheetId": 7,
                    "title": "Oglasi",
                    "gridProperties": {
                        "rowCount": 100,
                        "columnCount": 6,
                        "frozenRowCount": 1,
                        "frozenColumnCount": 1,
                    },
                },
                "conditionalFormats": [
                    {
                        "ranges": [{"sheetId": 7}],
                        "booleanRule": {
                            "condition": {
                                "type": "TEXT_EQ",
                                "values": [{"userEnteredValue": "4 Odbili me"}],
                            },
                            "format": fmt,
                        },
                    }
                ],
                "basicFilter": {"range": {"sheetId": 7, "startRowIndex": 0, "endColumnIndex": 6}},
                "data": [
                    {
                        "columnMetadata": [{"pixelSize": 180}] * 6,
                        "rowMetadata": [{"pixelSize": 28}],
                        "rowData": [
                            {"values": [cell(t, userEnteredFormat=fmt) for t in header]},
                            {
                                "values": [
                                    cell("Acme"),
                                    cell("Engineer"),
                                    cell("https://example.test/1"),
                                    cell(
                                        "3 Cekam",
                                        userEnteredFormat={"textFormat": {"italic": True}},
                                        dataValidation={
                                            "condition": {
                                                "type": "ONE_OF_LIST",
                                                "values": [
                                                    {"userEnteredValue": "3 Cekam"},
                                                    {"userEnteredValue": "1 U toku"},
                                                ],
                                            }
                                        },
                                    ),
                                    {
                                        "userEnteredValue": {"formulaValue": "=1+1"},
                                        "effectiveValue": {"numberValue": 2},
                                    },
                                    cell("Keep this note"),
                                ]
                            },
                        ],
                    }
                ],
            }
        ],
    }


class Request:
    def __init__(self, call):
        self.call = call

    def execute(self, num_retries=0):
        assert num_retries == 0
        return self.call()


class FakeSheets:
    def __init__(self):
        self.data = document()
        self.document_id = "test-document"
        self.batches = []
        self.failure = None
        self.reads = []

    def spreadsheets(self):
        return self

    def get(self, **kwargs):
        assert kwargs["spreadsheetId"] == self.document_id
        self.reads.append(copy.deepcopy(kwargs))
        if kwargs.get("fields") == "spreadsheetId,sheets(properties)":
            return Request(
                lambda: {
                    "spreadsheetId": self.data["spreadsheetId"],
                    "sheets": [
                        {"properties": copy.deepcopy(s["properties"])} for s in self.data["sheets"]
                    ],
                }
            )
        return Request(lambda: copy.deepcopy(self.data))

    def getByDataFilter(self, **kwargs):
        assert kwargs["spreadsheetId"] == self.document_id
        self.reads.append(copy.deepcopy(kwargs))

        def read():
            result = {"spreadsheetId": self.data["spreadsheetId"], "sheets": []}
            for source in self.data["sheets"]:
                filters = [
                    f["gridRange"]
                    for f in kwargs["body"]["dataFilters"]
                    if f["gridRange"]["sheetId"] == source["properties"]["sheetId"]
                ]
                if not filters:
                    continue
                target = {k: copy.deepcopy(v) for k, v in source.items() if k != "data"}
                target["data"] = []
                cells = sheets.cell_map(source)
                for grid in filters:
                    start, end = (
                        grid.get("startRowIndex", 0),
                        grid.get("endRowIndex", max([r + 1 for r, c in cells] or [0])),
                    )
                    left, right = grid.get("startColumnIndex", 0), grid.get("endColumnIndex", 8)
                    block = {"startRow": start, "startColumn": left, "rowData": []}
                    if "columnMetadata" in kwargs["fields"]:
                        block["columnMetadata"] = copy.deepcopy(
                            source.get("data", [{}])[0].get("columnMetadata", [])
                        )
                    for r in range(start, end):
                        values = []
                        for c in range(left, right):
                            value = copy.deepcopy(cells.get((r, c), {}))
                            if "userEnteredFormat" not in kwargs["fields"]:
                                value = {
                                    k: v
                                    for k, v in value.items()
                                    if k in ("userEnteredValue", "effectiveValue", "hyperlink")
                                }
                            values.append(value)
                        block["rowData"].append({"values": values})
                    target["data"].append(block)
                result["sheets"].append(target)
            return result

        return Request(read)

    def batchUpdate(self, **kwargs):
        assert kwargs["spreadsheetId"] == self.document_id
        return Request(lambda: self.apply(kwargs["body"]["requests"]))

    def apply(self, requests):
        self.batches.append(copy.deepcopy(requests))
        if self.failure == "before":
            raise OSError("offline")
        working = copy.deepcopy(self.data)
        by_id = {s["properties"]["sheetId"]: s for s in working["sheets"]}
        for req in requests:
            if "addSheet" in req:
                s = {
                    "properties": copy.deepcopy(req["addSheet"]["properties"]),
                    "data": [{"rowData": []}],
                }
                working["sheets"].append(s)
                by_id[s["properties"]["sheetId"]] = s
            elif "updateCells" in req:
                q = req["updateCells"]
                assert q["fields"] in ("userEnteredValue", "userEnteredFormat.textFormat.link")
                s = by_id[q["start"]["sheetId"]]
                rows = s["data"][0]["rowData"]
                r, c = q["start"]["rowIndex"], q["start"]["columnIndex"]
                while len(rows) <= r:
                    rows.append({"values": []})
                values = rows[r].setdefault("values", [])
                incoming = q["rows"][0]["values"]
                while len(values) < c + len(incoming):
                    values.append({})
                for n, v in enumerate(incoming):
                    target = values[c + n]
                    if q["fields"] == "userEnteredValue":
                        target["userEnteredValue"] = copy.deepcopy(v["userEnteredValue"])
                        target.pop("effectiveValue", None)
                        text = v["userEnteredValue"].get("stringValue", "")
                        link = {"uri": "http://" + text} if text.endswith(".io") else None
                    else:
                        link = v.get("userEnteredFormat", {}).get("textFormat", {}).get("link")
                    if link:
                        target.setdefault("userEnteredFormat", {}).setdefault("textFormat", {})[
                            "link"
                        ] = copy.deepcopy(link)
                    else:
                        target.get("userEnteredFormat", {}).get("textFormat", {}).pop("link", None)
                        if target.get("userEnteredFormat", {}).get("textFormat") == {}:
                            target["userEnteredFormat"].pop("textFormat")
                        if target.get("userEnteredFormat") == {}:
                            target.pop("userEnteredFormat")
            elif "appendDimension" in req:
                q = req["appendDimension"]
                by_id[q["sheetId"]]["properties"]["gridProperties"]["rowCount"] += q["length"]
            elif "repeatCell" in req:
                # Apply format to new sheets only; enough to test saved new-sheet styles.
                q = req["repeatCell"]
                assert q["range"]["sheetId"] != 7
            elif "setBasicFilter" in req:
                q = req["setBasicFilter"]["filter"]
                by_id[q["range"]["sheetId"]]["basicFilter"] = q
            elif "updateDimensionProperties" in req:
                q = req["updateDimensionProperties"]
                assert q["range"]["sheetId"] != 7
            else:
                raise AssertionError(req)
        self.data = working
        if self.failure == "after":
            raise OSError("connection lost after commit")
        return {}


class SheetsFixture:
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.api = FakeSheets()
        from jobmailgate.runtime import create_application
        from jobmailgate.settings import Settings

        settings = Settings(
            backend="sheets",
            spreadsheet_id="test-document",
            workbook=root / "unused.xlsx",
            state=root / "state",
            auth=root / "auth",
            log=root / "log",
        )
        scope = create_application(settings).scope()
        scope.__enter__()
        self.addCleanup(scope.__exit__, None, None, None)
        p = patch.object(sheets, "service", return_value=self.api)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)
        sheets.save_binding(sheets.discover_binding(self.api.data))
        self.job = workbook.refresh()[0][0]
        with store.connection(write=True) as con:
            con.execute(
                "INSERT INTO cases VALUES(?,?,?,?)", ("case1", self.job["id"], "First", store.now())
            )
            con.execute(
                "INSERT INTO cases VALUES(?,?,?,?)",
                ("case2", self.job["id"], "Second", store.now()),
            )
            for cid, mid in [("case1", "m1"), ("case2", "m2")]:
                con.execute(
                    "INSERT INTO messages VALUES(?,?,?,?,?,?)",
                    (self.job["id"], mid, "thread", "approved", cid, "{}"),
                )
        self.payload = {
            "job_status": "1 U toku",
            "cases": [
                {
                    "id": "case1",
                    "status": "1 U toku",
                    "applied_date": "2026-11-01",
                    "sources": ["m1"],
                    "stages": [
                        {
                            "number": 1,
                            "assigned_date": "2026-11-02",
                            "description": '=HYPERLINK("evil")',
                            "sources": ["m1"],
                        }
                    ],
                },
                {"id": "case2", "status": "3 Cekam", "sources": ["m2"]},
            ],
        }
