"""Tool-specific response contracts; external message/document fields remain JSON."""

from typing import Any, Literal

from pydantic import Field

from .errors import ErrorInfo
from .models import Job, Model, RunJob, RunState, ScanWindow, ToolMetadata, Trace, WriteState


class ToolResult(ToolMetadata):
    pass


class CatalogPage(ToolResult):
    jobs: list[Job]
    total: int
    next_offset: int | None
    inactive_identities: list[dict[str, Any]]
    inactive_identities_count: int
    inactive_next_offset: int | None


class HeaderPage(ToolResult):
    job_id: str
    total: int
    candidates: list[dict[str, Any]]
    next_offset: int | None
    run_id: str | None = None
    new_candidates: int | None = None
    low_confidence_count: int | None = None
    last_successful_scan: str | None = None
    ambiguous_rejection_policy: Literal["needs_attention", "fifo"] | None = None
    rejection_policy_version: int | None = None
    scan_window: ScanWindow | None = None
    carried_unfinished: int | None = None
    analysis_candidates: int | None = None


class Messages(ToolResult):
    messages: list[dict[str, Any]]
    warning: str
    view: Literal["clean", "full"]
    job_id: str | None = None
    original_available: bool | None = None
    next_cursor: str | None = None


class Assignment(ToolResult):
    job_id: str
    case_id: str
    assigned_message_ids: list[str]


class History(ToolResult):
    job_id: str
    rows: list[dict[str, Any]]


class Review(ToolResult):
    counts: dict[str, int]
    pending_assessments: dict[str, int]
    pending_not_reassessed: int
    cases: list[dict[str, str]]
    header_candidates: int
    agent_assignments: int
    last_successful_scan: str | None
    last_read: str | None
    recent_runs: list[dict[str, Any]]
    pending_proposal_ids: list[str]


class Prepared(ToolResult):
    proposal_id: str
    state: Literal["ready_to_apply"]


class Completed(ToolResult):
    run_id: str
    job_id: str
    state: RunState
    remaining: int


class AppliedItem(Model):
    proposal_id: str
    state: WriteState
    error: ErrorInfo | None = None
    replayed: bool | None = None
    recovered_after_error: bool | None = None
    analysis_id: str | None = None
    analysis_state: (
        Literal["pending", "completed", "applied_unfinished", "format_changed"] | None
    ) = None
    analysis_error: ErrorInfo | None = None


class Applied(ToolResult):
    results: list[AppliedItem]
    metrics: dict[str, int | float] = Field(default_factory=dict)


class CatalogSearch(ToolResult):
    results: list[RunJob]
    run_id: str | None = None
    mode: Literal["updates", "reconcile", "cached"] | None = None
    metrics: dict[str, int | float] = Field(default_factory=dict)
    ambiguous_rejection_policy: Literal["needs_attention", "fifo"] | None = None
    rejection_policy_version: int | None = None


class WorkspaceStatus(ToolResult):
    source: dict[str, str]
    discovery: dict[str, Any]
    analysis: dict[str, Any]
    writes: dict[str, Any]
    unfinished_runs: list[dict[str, str]]
    pending_proposal_ids: list[str]
    active_search_runs: list[dict[str, str]]
    latest_search_run: dict[str, str] | None
    unfinished_run_count: int
    history_gap_count: int
    history_gaps: list[dict[str, Any]]
    pending_proposal_count: int
    unfinished_next_offset: int | None
    gap_next_offset: int | None


class SearchStarted(ToolResult):
    run_id: str | None = None
    state: Literal["queued", "running", "completed", "interrupted", "preview"]
    catalog_count: int
    selected_count: int
    excluded_count: int
    windows: dict[str, int] = Field(default_factory=dict)
    reasons: dict[str, int] = Field(default_factory=dict)


class Diagnostics(ToolResult):
    call: Trace
    payload_bytes: dict[str, int | None]
    measurement_scope: str


class ReviewBatch(ToolResult):
    run_id: str
    candidates: list[dict[str, Any]]
    next_cursor: str | None


class BatchItemResult(Model):
    request_id: str
    job_id: str
    state: Literal["prepared", "completed", "error", "applied_unfinished", "format_changed"]
    analysis_id: str | None = None
    proposal_id: str | None = None
    case_ids: dict[str, str] | None = None
    reused: bool | None = None
    error: ErrorInfo | None = None


class PreparedBatch(ToolResult):
    run_id: str
    results: list[BatchItemResult]
