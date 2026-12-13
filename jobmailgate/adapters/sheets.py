"""Fixed-document Sheets storage with targeted, presentation-preserving updates."""

import copy
import hashlib
import json
import re
from contextlib import contextmanager
from typing import Any, Iterator

from filelock import FileLock, Timeout
from googleapiclient.errors import HttpError

from jobmailgate import config, metrics, store
from jobmailgate.domain.errors import (
    AuthorizationError,
    ConflictError,
    UncertainWriteError,
    UpstreamError,
)

FIELDS = (
    "spreadsheetId,properties,namedRanges,developerMetadata,sheets(properties,basicFilter,filterViews,"
    "conditionalFormats,bandedRanges,merges,protectedRanges,tables,charts,slicers,developerMetadata,"
    "data(startRow,startColumn,rowData(values(userEnteredValue,"
    "effectiveValue,formattedValue,hyperlink,userEnteredFormat,dataValidation,note,textFormatRuns,chipRuns)),"
    "rowMetadata(pixelSize,hiddenByUser),columnMetadata(pixelSize,hiddenByUser)))"
)


def check_document_id() -> Any:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", config.SPREADSHEET_ID or ""):
        raise ValueError("Set a valid JOBMAILGATE_SPREADSHEET_ID.")


def execute(request: Any) -> Any:
    try:
        return request.execute(num_retries=0)
    except HttpError as exc:
        code = exc.resp.status
        try:
            error = json.loads(exc.content).get("error", {})
            reasons = [
                x.get("reason", "") for x in error.get("errors", []) + error.get("details", [])
            ]
            reasons = sorted(
                {r for r in reasons if isinstance(r, str) and re.fullmatch(r"[A-Za-z_]{1,80}", r)}
            )
            services = sorted(
                {
                    x.get("metadata", {}).get("service")
                    for x in error.get("details", [])
                    if x.get("metadata", {}).get("service")
                    in ("drive.googleapis.com", "sheets.googleapis.com", "picker.googleapis.com")
                }
            )
        except (ValueError, TypeError, AttributeError):
            reasons, services = [], []
        detail = "; ".join(reasons + services)
        if any(r in reasons for r in ("accessNotConfigured", "SERVICE_DISABLED")):
            hint = "Enable the indicated API in the OAuth client Google Cloud project, then retry authorization."
        else:
            hint = (
                "Check API enablement, authorization scopes and edit access to the configured file."
            )
        raise (
            AuthorizationError
            if code in (401, 403)
            and not any(r in reasons for r in ("accessNotConfigured", "SERVICE_DISABLED"))
            else UpstreamError
        )(
            f"Google Sheets/Drive request failed (HTTP {code}"
            + (f"; {detail}" if detail else "")
            + f"). {hint}"
        ) from None


def service(*, persist_credentials: bool = True) -> Any:
    from jobmailgate import clients
    from jobmailgate.sheets_auth import api, credentials

    if not persist_credentials:
        return api("sheets", "v4", credentials(persist_credentials=False))
    return clients.get("sheets", lambda: api("sheets", "v4"))


def fetch(client: Any = None) -> dict[str, Any]:
    check_document_id()
    data = execute(
        (client or service())
        .spreadsheets()
        .get(spreadsheetId=config.SPREADSHEET_ID, includeGridData=True, fields=FIELDS)
    )
    if data.get("spreadsheetId") != config.SPREADSHEET_ID:
        raise ValueError("Google returned a different document; access refused.")
    return dict(data)


VALUE_FIELDS = (
    "spreadsheetId,sheets(properties,merges,data(startRow,startColumn,"
    "rowData(values(userEnteredValue,effectiveValue,hyperlink))))"
)
STYLE_FIELDS = (
    "spreadsheetId,sheets(properties,merges,data(startRow,startColumn,"
    "rowData(values(userEnteredValue,effectiveValue,hyperlink,userEnteredFormat,"
    "dataValidation,note,textFormatRuns,chipRuns)),columnMetadata(pixelSize)))"
)


def filtered(client: Any, ranges: Any, fields: Any = VALUE_FIELDS) -> dict[str, Any]:
    with metrics.measure("sheets_read"):
        metrics.add("sheets_read_requests")
        result = metrics.response_size(
            execute(
                client.spreadsheets().getByDataFilter(
                    spreadsheetId=config.SPREADSHEET_ID,
                    body={
                        "includeGridData": True,
                        "dataFilters": [{"gridRange": r} for r in ranges],
                    },
                    fields=fields,
                )
            )
        )
    if result.get("spreadsheetId") != config.SPREADSHEET_ID:
        raise ValueError("Google returned a different document; access refused.")
    return dict(result)


def catalog_data(client: Any = None) -> Any:
    return filtered(
        client or service(),
        [{"sheetId": binding()["sheet_id"], "startColumnIndex": 0, "endColumnIndex": 4}],
    )


def working_data(client: Any = None) -> dict[str, Any]:
    client = client or service()
    with metrics.measure("sheets_read"):
        metrics.add("sheets_read_requests")
        meta = metrics.response_size(
            execute(
                client.spreadsheets().get(
                    spreadsheetId=config.SPREADSHEET_ID, fields="spreadsheetId,sheets(properties)"
                )
            )
        )
    if meta.get("spreadsheetId") != config.SPREADSHEET_ID:
        raise ValueError("Google returned a different document; access refused.")
    sid = binding()["sheet_id"]
    selected = [
        s
        for s in meta.get("sheets", [])
        if s["properties"]["sheetId"] == sid or managed_name(s["properties"]["title"])
    ]
    if not any(s["properties"]["sheetId"] == sid for s in selected):
        raise ValueError("The bound job sheet was removed; no write is allowed.")
    data = filtered(
        client,
        [
            {
                "sheetId": s["properties"]["sheetId"],
                "startColumnIndex": 0,
                "endColumnIndex": 4 if s["properties"]["sheetId"] == sid else 8,
            }
            for s in selected
        ],
    )
    validate_document(data)
    return dict(data)


def status_data(row: int, client: Any = None) -> dict[str, Any]:
    """Read the pinned catalog header and the A:D cells of one physical row."""
    sheet_id = binding()["sheet_id"]
    return filtered(
        client or service(),
        [
            {
                "sheetId": sheet_id,
                "startRowIndex": 0,
                "endRowIndex": 1,
                "startColumnIndex": 0,
                "endColumnIndex": 4,
            },
            {
                "sheetId": sheet_id,
                "startRowIndex": row - 1,
                "endRowIndex": row,
                "startColumnIndex": 0,
                "endColumnIndex": 4,
            },
        ],
        STYLE_FIELDS,
    )


def target_presentation(data: Any, jobs_payloads: Any, client: Any = None) -> Any:
    """Read presentation only for cells to be written and main-sheet style templates."""
    main = main_sheet(data)
    sid = main["properties"]["sheetId"]
    ranges = [
        {
            "sheetId": sid,
            "startRowIndex": 0,
            "endRowIndex": 2,
            "startColumnIndex": 0,
            "endColumnIndex": 4,
        }
    ]
    for job, payload in jobs_payloads:
        if payload.get("job_status"):
            ranges.append(
                {
                    "sheetId": sid,
                    "startRowIndex": job["row"] - 1,
                    "endRowIndex": job["row"],
                    "startColumnIndex": 3,
                    "endColumnIndex": 4,
                }
            )
        ids = {c["id"] for c in payload["cases"]}
        for sheet in data["sheets"]:
            if not managed_name(sheet["properties"]["title"]):
                continue
            records = sheet_rows(sheet, 8)
            for index, row in enumerate(records[1:], 1):
                if row[0] in ids:
                    ranges.append(
                        {
                            "sheetId": sheet["properties"]["sheetId"],
                            "startRowIndex": index,
                            "endRowIndex": index + 1,
                            "startColumnIndex": 0,
                            "endColumnIndex": 8,
                        }
                    )
            # Append targets can already have formatting even when their values are empty.
            count = sum(c["id"] not in {r[0] for r in records[1:]} for c in payload["cases"])
            if count:
                ranges.append(
                    {
                        "sheetId": sheet["properties"]["sheetId"],
                        "startRowIndex": max(len(records), 1),
                        "endRowIndex": min(
                            sheet["properties"]["gridProperties"]["rowCount"],
                            max(len(records), 1) + sum(len(p["cases"]) for _, p in jobs_payloads),
                        ),
                        "startColumnIndex": 0,
                        "endColumnIndex": 8,
                    }
                )
    ranges = list(
        {
            json.dumps(r, sort_keys=True): r
            for r in ranges
            if r.get("endRowIndex", 1) > r.get("startRowIndex", 0)
        }.values()
    )
    styles = filtered(client or service(), ranges, STYLE_FIELDS)
    by_id = {s["properties"]["sheetId"]: s for s in data["sheets"]}
    for source in styles.get("sheets", []):
        dest = by_id[source["properties"]["sheetId"]]
        dest.setdefault("data", []).extend(source.get("data", []))
    return dict(data)


@contextmanager
def write_lock() -> Iterator[Any]:
    config.STATE.mkdir(parents=True, exist_ok=True)
    try:
        with FileLock(str(config.STATE / "sheets-write.lock"), timeout=30):
            yield
    except Timeout:
        raise ValueError("Another Sheets write is in progress. Try again later.") from None


def binding_path() -> Any:
    return config.STATE / "sheets-binding.json"


def save_binding(binding: Any) -> Any:
    config.STATE.mkdir(parents=True, exist_ok=True)
    path = binding_path()
    if path.exists():
        old = json.loads(path.read_text(encoding="utf-8"))
        if old.get("spreadsheet_id") != binding["spreadsheet_id"]:
            raise ValueError(
                "This state directory belongs to another document. Choose a fresh JOBMAILGATE_STATE."
            )
    elif (config.STATE / "state.sqlite3").exists():
        with store.connection() as con:
            if con.execute("SELECT 1 FROM jobs LIMIT 1").fetchone():
                raise ValueError(
                    "This database already contains job history. Use a fresh JOBMAILGATE_STATE for Sheets."
                )
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(binding), encoding="utf-8")
    tmp.replace(path)


def binding() -> Any:
    check_document_id()
    if not binding_path().exists():
        raise ValueError("Sheets setup required: uv run python -m jobmailgate sheets-auth")
    value = json.loads(binding_path().read_text(encoding="utf-8"))
    if value.get("spreadsheet_id") != config.SPREADSHEET_ID:
        raise ValueError(
            "Sheets binding belongs to another document. Use a separate state directory."
        )
    return value


def cell_map(sheet: Any) -> Any:
    result = {}
    for block in sheet.get("data", []):
        for r, row in enumerate(block.get("rowData", []), block.get("startRow", 0)):
            for c, cell in enumerate(row.get("values", []), block.get("startColumn", 0)):
                if cell:
                    result[r, c] = cell
    return dict(result)


def value(cell: Any) -> Any:
    v = cell.get("effectiveValue", cell.get("userEnteredValue", {}))
    if "errorValue" in v:
        raise ValueError("Spreadsheet contains an error in a required cell.")
    return v.get("stringValue", v.get("numberValue", v.get("boolValue", "")))


def sheet_rows(sheet: Any, width: Any) -> Any:
    cells = cell_map(sheet)
    last = max((r for (r, c), cell in cells.items() if c < width and value(cell) != ""), default=-1)
    return [[value(cells.get((r, c), {})) for c in range(width)] for r in range(last + 1)]


def valid_headers(sheet: Any) -> Any:
    grid = sheet.get("properties", {})
    if (
        grid.get("sheetType", "GRID") != "GRID"
        or grid.get("gridProperties", {}).get("columnCount", 0) < 4
    ):
        return False
    rows = sheet_rows(sheet, 4)
    if not rows:
        return False
    h = [" ".join(str(x).split()).casefold() for x in rows[0]]
    return (
        h[0] == "firma"
        and h[1] in ("naslov oglasa ili rola", "pozicija")
        and h[2] in ("direktan link", "link", "url", "link oglasa", "oglas")
        and h[3] == "status"
    )


def discover_binding(data: Any) -> Any:
    candidates = [s for s in data.get("sheets", []) if valid_headers(s)]
    jobs = [s for s in candidates if s["properties"]["title"] == "jobs"]
    if len(jobs) == 1:
        candidates = jobs
    if len(candidates) != 1:
        raise ValueError(
            "Expected exactly one job sheet with Firma, Naslov oglasa ili rola, link and Status headers."
        )
    return {
        "spreadsheet_id": config.SPREADSHEET_ID,
        "sheet_id": candidates[0]["properties"]["sheetId"],
    }


def main_sheet(data: Any, bound: Any = None) -> Any:
    bound = bound or binding()
    found = [s for s in data.get("sheets", []) if s["properties"]["sheetId"] == bound["sheet_id"]]
    if len(found) != 1 or not valid_headers(found[0]):
        raise ValueError(
            "The bound job sheet was removed or its required headers changed. No write is allowed."
        )
    return found[0]


def managed_name(name: Any) -> bool:
    return name == "Prijave" or bool(re.fullmatch(r"Faza [1-9][0-9]*", name))


def validate_document(data: Any, bound: Any = None) -> Any:
    from jobmailgate.proposals import CASE_HEADERS, STAGE_HEADERS

    main = main_sheet(data, bound)
    if managed_name(main["properties"]["title"]):
        raise ValueError("The job sheet cannot use a reserved application/stage name.")
    for s in data.get("sheets", []):
        name = s["properties"]["title"]
        if not managed_name(name):
            continue
        grid = s["properties"].get("gridProperties", {})
        if s["properties"].get("sheetType", "GRID") != "GRID" or grid.get("columnCount", 0) < 8:
            raise ValueError(f"Managed sheet {name} must be a grid with at least eight columns.")
        expected = CASE_HEADERS if name == "Prijave" else STAGE_HEADERS
        records = sheet_rows(s, 8)
        if not records or records[0] != expected:
            raise ValueError(f"Incompatible managed sheet {name}. No changes made.")
        ids = [r[0] for r in records[1:] if r[0]]
        if len(ids) != len(set(ids)):
            raise ValueError(f"Duplicate application IDs in {name}.")
    return main


def snapshot() -> dict[str, Any]:
    bound = binding()
    data = fetch()
    validate_document(data, bound)
    return dict(data)


def digest(data: Any) -> str:
    stable = copy.deepcopy(data)
    # Formula results can change without a user edit; hash entered values and structure.
    for s in stable.get("sheets", []):
        for block in s.get("data", []):
            for row in block.get("rowData", []):
                for cell in row.get("values", []):
                    for k in ("effectiveValue", "formattedValue", "hyperlink"):
                        cell.pop(k, None)
    return hashlib.sha256(
        json.dumps(stable, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
    ).hexdigest()


def rows(data: Any = None) -> list[dict[str, Any]]:
    data = catalog_data() if data is None else data
    sheet = main_sheet(data)
    records = sheet_rows(sheet, 4)
    cells = cell_map(sheet)
    return [
        {
            "row": n,
            "company": str(r[0]).strip(),
            "title": str(r[1]).strip(),
            "url": str(cells.get((n - 1, 2), {}).get("hyperlink") or r[2] or "").strip(),
            "status": str(r[3] or "").strip(),
        }
        for n, r in enumerate(records[1:], 2)
        if r[0] and r[1]
    ]


def application_history(job_id: str) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    for s in working_data().get("sheets", []):
        if managed_name(s["properties"]["title"]):
            records = sheet_rows(s, 8)
            result.extend(
                {"sheet": s["properties"]["title"], "values": dict(zip(records[0], r))}
                for r in records[1:]
                if r[1] == job_id
            )
    return result


def entered(text: Any) -> Any:
    # Explicit stringValue makes even '=...', '+...', '@...' literal data.
    return {} if text is None or text == "" else {"stringValue": str(text)}


def prepare(data: Any, job: Any, payload: Any, *, status_cell_only: bool = False) -> Any:
    """Build one atomic batch: values only on existing sheets; style only new sheets."""
    from jobmailgate.proposals import CASE_HEADERS, STAGE_HEADERS

    main = validate_document(data)
    matches = [r for r in rows(data) if r["row"] == job["row"]]
    if len(matches) != 1 or any(matches[0][k] != job[k] for k in ("company", "title", "url")):
        raise ConflictError("Job row changed. Create a new proposal.")
    requests, writes, additions = [], [], []
    by_name = {s["properties"]["title"]: s for s in data["sheets"]}
    used = {s["properties"]["sheetId"] for s in data["sheets"]}

    def write(s: Any, r: Any, c: Any, values: Any) -> Any:
        sid = s["properties"]["sheetId"]
        cells = cell_map(s)
        for i in range(len(values)):
            cell = cells.get((r, c + i), {})
            if (
                "formulaValue" in cell.get("userEnteredValue", {})
                or cell.get("textFormatRuns")
                or cell.get("chipRuns")
            ):
                raise ConflictError(
                    "A target cell contains a formula or rich text; refusing to overwrite it."
                )
            for merged in s.get("merges", []):
                if merged.get("startRowIndex", 0) <= r < merged.get(
                    "endRowIndex", 0
                ) and merged.get("startColumnIndex", 0) <= c + i < merged.get("endColumnIndex", 0):
                    raise ConflictError(
                        "A target cell is merged; refusing to change the existing layout."
                    )
        typed = [{"userEnteredValue": entered(v)} for v in values]
        requests.append(
            {
                "updateCells": {
                    "start": {"sheetId": sid, "rowIndex": r, "columnIndex": c},
                    "rows": [{"values": typed}],
                    "fields": "userEnteredValue",
                }
            }
        )
        links = []
        for index in range(len(values)):
            previous_link = (
                cells.get((r, c + index), {})
                .get("userEnteredFormat", {})
                .get("textFormat", {})
                .get("link")
            )
            text_format = {"link": copy.deepcopy(previous_link)} if previous_link else {}
            links.append({"userEnteredFormat": {"textFormat": text_format}})
        requests.append(
            {
                "updateCells": {
                    "start": {"sheetId": sid, "rowIndex": r, "columnIndex": c},
                    "rows": [{"values": links}],
                    "fields": "userEnteredFormat.textFormat.link",
                }
            }
        )
        writes.append(
            {"sheet_id": sid, "row": r, "column": c, "values": [entered(v) for v in values]}
        )

    def get_sheet(name: Any) -> Any:
        if name in by_name:
            return by_name[name]
        sid = max(used, default=0) + 1
        used.add(sid)
        row_count = max(2, len(payload["cases"]) + 1)
        props = {
            "sheetId": sid,
            "title": name,
            "gridProperties": {"rowCount": row_count, "columnCount": 8, "frozenRowCount": 1},
        }
        s = {"properties": props, "data": []}
        by_name[name] = s
        additions.append({"sheet_id": sid, "title": name})
        requests.append({"addSheet": {"properties": props}})
        # Copy header/body cell formats and column widths, without formulas or validation.
        source = cell_map(main)
        for c in range(8):
            for r in (0, 1):
                fmt = copy.deepcopy(source.get((r, min(c, 3)), {}).get("userEnteredFormat", {}))
                fmt.get("textFormat", {}).pop("link", None)
                if fmt:
                    requests.append(
                        {
                            "repeatCell": {
                                "range": {
                                    "sheetId": sid,
                                    "startRowIndex": r,
                                    "endRowIndex": 1 if r == 0 else row_count,
                                    "startColumnIndex": c,
                                    "endColumnIndex": c + 1,
                                },
                                "cell": {"userEnteredFormat": fmt},
                                "fields": "userEnteredFormat",
                            }
                        }
                    )
        widths: list[Any] = next(
            (b["columnMetadata"] for b in main.get("data", []) if b.get("columnMetadata")), []
        )
        for c in range(8):
            width = widths[c].get("pixelSize", 175) if c < len(widths) else 175
            requests.append(
                {
                    "updateDimensionProperties": {
                        "range": {
                            "sheetId": sid,
                            "dimension": "COLUMNS",
                            "startIndex": c,
                            "endIndex": c + 1,
                        },
                        "properties": {"pixelSize": width},
                        "fields": "pixelSize",
                    }
                }
            )
        requests.append(
            {
                "setBasicFilter": {
                    "filter": {
                        "range": {
                            "sheetId": sid,
                            "startRowIndex": 0,
                            "startColumnIndex": 0,
                            "endColumnIndex": 8,
                        }
                    }
                }
            }
        )
        write(s, 0, 0, CASE_HEADERS if name == "Prijave" else STAGE_HEADERS)
        return s

    if payload.get("job_status"):
        write(main, job["row"] - 1, 3, [payload["job_status"]])
    if status_cell_only and not payload["cases"]:
        return {"requests": requests, "writes": writes, "additions": additions}
    desired: dict[str, dict[str, Any]] = {"Prijave": {}}
    for item in payload["cases"]:
        cid = item["id"]
        desired["Prijave"][cid] = [
            cid,
            job["id"],
            job["company"],
            job["title"],
            item.get("applied_date"),
            item.get("status"),
            ", ".join(item.get("sources", [])),
            item.get("note"),
        ]
        for stage in item.get("stages", []):
            desired.setdefault("Faza " + str(stage["number"]), {})[cid] = [
                cid,
                job["id"],
                job["company"],
                job["title"],
                stage.get("assigned_date"),
                stage.get("description"),
                ", ".join(stage.get("sources", [])),
                stage.get("note"),
            ]
    # Omitted stages are removed by clearing only their managed values, never deleting rows.
    for name in by_name:
        if managed_name(name):
            desired.setdefault(name, {})
    proposed_ids = {x["id"] for x in payload["cases"]}
    for name, target in desired.items():
        s = get_sheet(name)
        records = sheet_rows(s, 8)
        existing = {r[0]: n for n, r in enumerate(records[1:], 1) if r[0]}
        for cid in proposed_ids & existing.keys():
            r = existing[cid]
            if records[r][1] != job["id"]:
                raise ConflictError("Application ID belongs to another job; refusing overwrite.")
            write(s, r, 0, target.get(cid, [""] * 8))
        new = [(cid, v) for cid, v in target.items() if cid not in existing]
        last_used = max(
            (
                r + 1
                for (r, c), cell in cell_map(s).items()
                if cell.get("userEnteredValue")
                and any(v != "" for v in cell["userEnteredValue"].values())
            ),
            default=1,
        )
        next_row = max(len(records), last_used, 1)
        needed = next_row + len(new)
        capacity = s["properties"]["gridProperties"]["rowCount"]
        if needed > capacity:
            requests.append(
                {
                    "appendDimension": {
                        "sheetId": s["properties"]["sheetId"],
                        "dimension": "ROWS",
                        "length": needed - capacity,
                    }
                }
            )
        for i, (_, record) in enumerate(new):
            if next_row + i >= capacity:
                source = cell_map(main)
                for column in range(8):
                    fmt = copy.deepcopy(
                        source.get((1, min(column, 3)), {}).get("userEnteredFormat", {})
                    )
                    fmt.get("textFormat", {}).pop("link", None)
                    if fmt:
                        requests.append(
                            {
                                "repeatCell": {
                                    "range": {
                                        "sheetId": s["properties"]["sheetId"],
                                        "startRowIndex": next_row + i,
                                        "endRowIndex": next_row + i + 1,
                                        "startColumnIndex": column,
                                        "endColumnIndex": column + 1,
                                    },
                                    "cell": {"userEnteredFormat": fmt},
                                    "fields": "userEnteredFormat",
                                }
                            }
                        )
            write(s, next_row + i, 0, record)
    return {"requests": requests, "writes": writes, "additions": additions}


def matches_plan(data: Any, plan: Any) -> Any:
    by_id = {s["properties"]["sheetId"]: s for s in data.get("sheets", [])}
    for addition in plan["additions"]:
        if (
            by_id.get(addition["sheet_id"], {}).get("properties", {}).get("title")
            != addition["title"]
        ):
            return False
    maps = {sid: cell_map(s) for sid, s in by_id.items()}
    for write in plan["writes"]:
        if write["sheet_id"] not in maps:
            return False
        for i, expected in enumerate(write["values"]):
            actual = (
                maps[write["sheet_id"]]
                .get((write["row"], write["column"] + i), {})
                .get("userEnteredValue", {})
            )
            if actual != expected:
                return False
    return True


def formatting(data: Any) -> Any:
    """Static existing-sheet presentation for before/after verification."""
    out = {
        "document": {
            k: copy.deepcopy(data[k])
            for k in ("properties", "namedRanges", "developerMetadata")
            if k in data
        }
    }
    for s in data.get("sheets", []):
        sid = s["properties"]["sheetId"]
        static = copy.deepcopy(s)
        static["properties"].get("gridProperties", {}).pop("rowCount", None)
        for block in static.get("data", []):
            # Value-only cells added during a write must not create false format differences.
            block.pop("rowData", None)
        static["cell_presentation"] = {
            f"{r}:{c}": {
                k: v
                for k, v in cell.items()
                if k
                in ("userEnteredFormat", "dataValidation", "note", "textFormatRuns", "chipRuns")
            }
            for (r, c), cell in cell_map(s).items()
            if any(
                k in cell
                for k in (
                    "userEnteredFormat",
                    "dataValidation",
                    "note",
                    "textFormatRuns",
                    "chipRuns",
                )
            )
        }
        out[sid] = static
    return out


def apply(proposal_id: str) -> Any:
    with write_lock():
        with store.connection() as con:
            doc = con.execute(
                "SELECT trace_id FROM document_proposals WHERE proposal_id=?", (proposal_id,)
            ).fetchone()
        trace = store.TRACE_ID.set(doc["trace_id"] if doc else store.TRACE_ID.get())
        try:
            return _apply_locked(proposal_id)
        finally:
            store.TRACE_ID.reset(trace)


def _apply_locked(proposal_id: str) -> Any:
    """Human-confirmed entry point. Durable journal handles ambiguous network outcomes."""
    from jobmailgate import proposals

    # The public apply() holds the interprocess lock for recovery, validation and write.
    with store.connection() as con:
        row = con.execute("SELECT * FROM proposals WHERE id=?", (proposal_id,)).fetchone()
        doc = con.execute(
            "SELECT * FROM document_proposals WHERE proposal_id=?", (proposal_id,)
        ).fetchone()
    if not row or not doc or doc["document_id"] != config.SPREADSHEET_ID:
        raise ValueError("Proposal does not belong to this Sheets document.")
    backup = config.STATE / "sheets-backups" / (proposal_id + ".json")
    if row["state"] == "applied":
        return str(backup)
    if row["state"] != "pending":
        raise ValueError("Proposal is no longer pending.")
    current = snapshot()
    with store.connection() as con:
        unsettled = con.execute(
            "SELECT p.id FROM proposals p JOIN document_proposals d ON p.id=d.proposal_id "
            "WHERE p.state='pending' AND d.document_id=? AND d.outcome IN ('sending','uncertain') AND p.id<>?",
            (config.SPREADSHEET_ID, proposal_id),
        ).fetchall()
    if unsettled:
        raise UncertainWriteError(
            "Another proposal has an unresolved write. Confirm that proposal first so its outcome can be checked."
        )
    plan = json.loads(doc["journal"]) if doc["journal"] else None
    if plan and matches_plan(current, plan):
        finish(proposal_id, backup, plan, current, json.loads(doc["snapshot"]), recovered=True)
        return str(backup)
    if digest(current) != row["workbook_hash"]:
        raise ValueError(
            "Document changed or previous write outcome is uncertain. Review the document and create a new proposal; no automatic retry."
        )
    payload = json.loads(row["body"])
    job = proposals.validate(row["job_id"], payload)
    # validate() refreshes the workbook; take a fresh snapshot to detect edits during validation.
    current = snapshot()
    if digest(current) != row["workbook_hash"]:
        raise ConflictError("Document changed during validation. Create a new proposal.")
    plan = prepare(current, job, payload)
    backup.parent.mkdir(parents=True, exist_ok=True)
    backup.write_text(
        json.dumps(
            {"document_id": config.SPREADSHEET_ID, "before": current, "plan": plan},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    with store.connection(write=True) as con:
        con.execute(
            "UPDATE document_proposals SET journal=?,outcome=? WHERE proposal_id=?",
            (json.dumps(plan, ensure_ascii=False), "sending", proposal_id),
        )
    store.audit(
        "sheets_write_started",
        proposal_id=proposal_id,
        document_id=config.SPREADSHEET_ID,
        ranges=[{k: v for k, v in w.items() if k != "values"} for w in plan["writes"]],
        backup=str(backup),
    )
    try:
        if plan["requests"]:
            execute(
                service()
                .spreadsheets()
                .batchUpdate(
                    spreadsheetId=config.SPREADSHEET_ID,
                    body={"requests": plan["requests"], "includeSpreadsheetInResponse": False},
                )
            )
        after = snapshot()
    except Exception:
        with store.connection(write=True) as con:
            con.execute(
                "UPDATE document_proposals SET outcome=? WHERE proposal_id=?",
                ("uncertain", proposal_id),
            )
        store.audit(
            "sheets_write_uncertain", proposal_id=proposal_id, document_id=config.SPREADSHEET_ID
        )
        try:
            after = snapshot()
        except Exception:
            raise UncertainWriteError(
                "Write outcome uncertain. Reopen review when online; the server will verify before retrying."
            ) from None
        if not matches_plan(after, plan):
            raise UncertainWriteError(
                "Write not confirmed. Reopen review to verify the document before another attempt."
            ) from None
    if not matches_plan(after, plan):
        raise UncertainWriteError(
            "Post-write values differ. Inspect the document; do not retry blindly."
        )
    finish(proposal_id, backup, plan, after, current)
    return str(backup)


def finish(
    proposal_id: str, backup: Any, plan: Any, after: Any, before: Any, recovered: bool = False
) -> Any:
    original = formatting(before)
    actual = formatting(after)
    preserved = all(actual.get(sid) == fmt for sid, fmt in original.items())
    with store.connection(write=True) as con:
        con.execute("UPDATE proposals SET state='applied' WHERE id=?", (proposal_id,))
        con.execute(
            "UPDATE document_proposals SET outcome=? WHERE proposal_id=?",
            ("applied" if preserved else "applied_format_changed", proposal_id),
        )
    store.audit(
        "proposal_applied",
        proposal_id=proposal_id,
        document_id=config.SPREADSHEET_ID,
        backup=str(backup),
        recovered=recovered,
        formatting_preserved=preserved,
    )
    if not preserved:
        raise ValueError(
            "Values were saved, but presentation changed concurrently. Inspect the document; this proposal will not be replayed."
        )


def resolve_uncertain(proposal_id: str) -> Any:
    """Local human review only: archive an uncertain attempt, never replay or undo it."""
    with write_lock():
        with store.connection() as con:
            row = con.execute(
                "SELECT p.state,d.document_id,d.outcome,d.trace_id FROM proposals p "
                "JOIN document_proposals d ON p.id=d.proposal_id WHERE p.id=?",
                (proposal_id,),
            ).fetchone()
        if (
            not row
            or row["document_id"] != config.SPREADSHEET_ID
            or row["state"] != "pending"
            or row["outcome"] not in ("sending", "uncertain")
        ):
            raise ValueError("No unresolved Sheets write exists for this proposal.")
        current = snapshot()
        with store.connection(write=True) as con:
            con.execute(
                "UPDATE proposals SET state='reviewed_uncertain' WHERE id=?", (proposal_id,)
            )
            con.execute(
                "UPDATE document_proposals SET outcome='reviewed_uncertain' WHERE proposal_id=?",
                (proposal_id,),
            )
        token = store.TRACE_ID.set(row["trace_id"])
        try:
            store.audit(
                "sheets_uncertain_reviewed",
                proposal_id=proposal_id,
                document_id=config.SPREADSHEET_ID,
                current_fingerprint=digest(current),
            )
        finally:
            store.TRACE_ID.reset(token)
