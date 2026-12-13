"""Existing table conventions and typed application records."""

from dataclasses import dataclass
from typing import Literal, NotRequired, TypedDict

from .errors import ErrorInfo


def managed_name(name: str) -> bool:
    return name == "Prijave" or (name.startswith("Faza ") and name[5:].isdigit())


class StageInput(TypedDict):
    number: int
    assigned_date: NotRequired[str | None]
    description: NotRequired[str | None]
    note: NotRequired[str | None]
    sources: NotRequired[list[str]]
    date_unknown_reason: NotRequired[str | None]


class CaseInput(TypedDict):
    id: str
    applied_date: NotRequired[str | None]
    status: NotRequired[str | None]
    note: NotRequired[str | None]
    sources: NotRequired[list[str]]
    stages: NotRequired[list[StageInput]]
    date_unknown_reason: NotRequired[str | None]


class ProposalInput(TypedDict):
    cases: list[CaseInput]
    job_status: NotRequired[str | None]
    decision: NotRequired[dict[str, object] | None]


class IrrelevantInput(TypedDict):
    message_id: str
    reason: str


class AnalysisFactsInput(TypedDict, total=False):
    cases: list[CaseInput]
    irrelevant: list[IrrelevantInput]


@dataclass(frozen=True)
class SearchPlan:
    since: str
    scan: str
    start_date: str
    allow_full_scan: bool = True
    seed_checkpoint: bool = False
    backfill_history: bool = False


class CatalogRow(TypedDict):
    company: str
    title: str
    url: str
    status: str
    row: int
    id: NotRequired[str]


class ActiveCatalogRow(TypedDict):
    id: str
    company: str
    title: str
    url: str
    status: str
    row: int


class InactiveCatalogRow(TypedDict):
    id: str
    company: str
    title: str
    url: str
    row_number: int
    active: int


class RunScope(TypedDict):
    source_id: str
    account: str
    catalog: list[ActiveCatalogRow]


class HistoryRow(TypedDict):
    sheet: str
    values: dict[str, object]


class WriteOutcome(TypedDict):
    proposal_id: str
    state: Literal[
        "applied", "conflict", "error", "uncertain", "not_attempted", "applied_format_changed"
    ]
    error: NotRequired[str]
    error_code: NotRequired[str]
    replayed: NotRequired[bool]
    recovered_after_error: NotRequired[bool]
    analysis_id: NotRequired[str]
    analysis_state: NotRequired[
        Literal["pending", "completed", "applied_unfinished", "format_changed"]
    ]
    analysis_error: NotRequired[ErrorInfo]


class AssignmentResult(TypedDict):
    job_id: str
    case_id: str
    assigned_message_ids: list[str]


class CompletionResult(TypedDict):
    run_id: str
    job_id: str
    state: str
    remaining: int


class WriteBatchResult(TypedDict):
    results: list[WriteOutcome]
    metrics: dict[str, int | float]


class ScanWindow(TypedDict):
    kind: str
    since: str | None
    started_at: str
    completed_at: str
    before: NotRequired[str | None]


class RunJobResult(TypedDict):
    job_id: str
    state: str
    scan_window: NotRequired[ScanWindow]
    total_candidates: NotRequired[int]
    new_candidates: NotRequired[int]
    carried_unfinished: NotRequired[int]
    analysis_candidates: NotRequired[int]
    pending_proposal_ids: NotRequired[list[str]]
    error: NotRequired[str]
    skip_reason: NotRequired[str]


class DiscoveryResult(TypedDict):
    run_id: str
    mode: str
    results: list[RunJobResult]
    metrics: NotRequired[dict[str, int | float]]
    ambiguous_rejection_policy: NotRequired[str | None]
    rejection_policy_version: NotRequired[int | None]
