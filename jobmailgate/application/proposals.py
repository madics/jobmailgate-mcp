"""Proposal validation and legacy writes; V2 writes use the journaled batch layer."""

from datetime import date
from typing import Any

from jobmailgate import config, store, workbook
from jobmailgate.domain.records import ActiveCatalogRow, ProposalInput

CASE_HEADERS = [
    "ID prijave",
    "ID oglasa",
    "Firma",
    "Rola",
    "Datum prijave",
    "Status",
    "Izvori",
    "Napomena",
]
STAGE_HEADERS = [
    "ID prijave",
    "ID oglasa",
    "Firma",
    "Rola",
    "Datum dodele",
    "Opis",
    "Izvori",
    "Napomena",
]


def validate(job_id: str, payload: ProposalInput) -> ActiveCatalogRow:
    job = workbook.job(job_id)
    if not isinstance(payload, dict) or not isinstance(payload.get("cases"), list):
        raise ValueError("Proposal must contain a cases array.")
    cases, approved = store.SQLiteRepository(config.STATE).get_assignment_sources(job_id)
    seen = set()

    def text(value: object, limit: int = 2000) -> None:
        if value is not None and (not isinstance(value, str) or len(value) > limit):
            raise ValueError("Invalid text field")

    def day(value: str | None) -> None:
        if value:
            date.fromisoformat(value)

    def sources(case: str, values: list[str]) -> None:
        if not isinstance(values, list) or any((case, x) not in approved for x in values):
            raise ValueError(
                "Each source must be an agent-assigned or manually approved message for that application."
            )

    text(payload.get("job_status"))
    for item in payload["cases"]:
        cid = item.get("id")
        if not isinstance(cid, str) or cid not in cases or cid in seen:
            raise ValueError("Unknown or duplicate application id.")
        seen.add(cid)
        for field in ("status", "note"):
            text(item.get(field))
        day(item.get("applied_date"))
        sources(cid, item.get("sources", []))
        stage_numbers = set()
        for stage in item.get("stages", []):
            n = stage.get("number")
            if (
                not isinstance(n, int)
                or isinstance(n, bool)
                or n < 1
                or n > 100
                or n in stage_numbers
            ):
                raise ValueError("Stage numbers must be unique integers from 1 to 100.")
            stage_numbers.add(n)
            day(stage.get("assigned_date"))
            text(stage.get("description"))
            text(stage.get("note"))
            sources(cid, stage.get("sources", []))
    return job


def create(job_id: str, payload: ProposalInput) -> str:
    from jobmailgate.adapters import legacy

    return legacy.create(job_id, payload)


def safe(value: Any) -> Any:
    # Excel treats a leading equals sign as a formula; other prefixes are dangerous in CSV exports.
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def sheet_with_headers(wb: Any, name: Any, headers: Any) -> Any:
    from jobmailgate.adapters import legacy

    return legacy.sheet_with_headers(wb, name, headers)


def apply(proposal_id: str) -> Any:
    from jobmailgate.adapters import legacy

    return legacy.apply(proposal_id)
