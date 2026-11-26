"""Existing table conventions and typed application records."""

from typing import NotRequired, TypedDict


def managed_name(name: str) -> bool:
    return name == "Prijave" or (name.startswith("Faza ") and name[5:].isdigit())


class StageInput(TypedDict):
    number: int
    assigned_date: NotRequired[str | None]
    description: NotRequired[str]
    note: NotRequired[str]
    sources: NotRequired[list[str]]
    date_unknown_reason: NotRequired[str | None]


class CaseInput(TypedDict):
    id: str
    applied_date: NotRequired[str | None]
    status: NotRequired[str | None]
    note: NotRequired[str]
    sources: NotRequired[list[str]]
    stages: NotRequired[list[StageInput]]
    date_unknown_reason: NotRequired[str | None]


class ProposalInput(TypedDict):
    cases: list[CaseInput]
    job_status: NotRequired[str | None]
    decision: NotRequired[dict[str, object] | None]
