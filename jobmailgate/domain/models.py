"""Validated values shared by application services and MCP transports."""

from datetime import date
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .errors import ErrorInfo

Identifier = Annotated[str, Field(min_length=1, max_length=256)]
Text = Annotated[str, Field(max_length=2000)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RunState(StrEnum):
    PENDING = "pending"
    DISCOVERED = "discovered"
    COMPLETED = "completed"
    NEEDS_ATTENTION = "needs_attention"
    ERROR = "error"
    SKIPPED = "skipped"


class WriteState(StrEnum):
    APPLIED = "applied"
    CONFLICT = "conflict"
    ERROR = "error"
    UNCERTAIN = "uncertain"
    NOT_ATTEMPTED = "not_attempted"
    APPLIED_FORMAT_CHANGED = "applied_format_changed"


class Job(Model):
    id: Identifier
    row: int = Field(ge=2)
    company: str
    title: str
    status: str
    url: str = ""


class Dated(Model):
    sources: list[Identifier] = Field(default_factory=list, max_length=500)
    note: Text = ""
    date_unknown_reason: Text | None = None

    @field_validator("sources")
    @classmethod
    def unique_sources(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("Sources must be unique")
        return value


class Phase(Dated):
    number: int = Field(ge=1, le=100)
    assigned_date: str | None = None
    description: Text = ""

    @field_validator("assigned_date")
    @classmethod
    def valid_date(cls, value: str | None) -> str | None:
        if value:
            date.fromisoformat(value)
        return value


class Application(Dated):
    id: Identifier
    applied_date: str | None = None
    status: Text | None = None
    stages: list[Phase] = Field(default_factory=list, max_length=100)

    @field_validator("applied_date")
    @classmethod
    def valid_date(cls, value: str | None) -> str | None:
        if value:
            date.fromisoformat(value)
        return value

    @field_validator("stages")
    @classmethod
    def unique_stages(cls, value: list[Phase]) -> list[Phase]:
        if len(value) != len({stage.number for stage in value}):
            raise ValueError("Stage numbers must be unique")
        return value


class Decision(Model):
    """Provenance is recorded data, never proof of caller authorization."""

    note: Annotated[str, Field(min_length=1, max_length=2000)]
    message_ids: list[Identifier] = Field(default_factory=list)
    urls: list[str] = Field(default_factory=list)

    @field_validator("urls")
    @classmethod
    def web_urls(cls, value: list[str]) -> list[str]:
        if any(not url.startswith(("https://", "http://")) for url in value):
            raise ValueError("Decision URLs must use HTTP or HTTPS")
        return value


class Proposal(Model):
    job_status: Text | None = None
    cases: list[Application] = Field(default_factory=list, max_length=500)
    decision: Decision | None = None

    @model_validator(mode="after")
    def valid_change(self) -> "Proposal":
        if len(self.cases) != len({case.id for case in self.cases}):
            raise ValueError("Application IDs must be unique")
        if not self.job_status and not self.cases:
            raise ValueError("Proposal must change a status or application")
        return self


class AdministrativeChange(Model):
    request_id: Identifier
    job_id: Identifier
    expected_status: Text
    target_status: Annotated[str, Field(min_length=1, max_length=2000)]
    note: Annotated[str, Field(min_length=1, max_length=2000)]

    @model_validator(mode="after")
    def valid_decision(self) -> "AdministrativeChange":
        if not self.note.strip() or not self.target_status.strip():
            raise ValueError("Provide a target status and an administrative decision note.")
        if self.expected_status == self.target_status:
            raise ValueError("Target status must differ from the expected status.")
        return self


class Irrelevant(Model):
    message_id: Identifier
    reason: Annotated[str, Field(min_length=1, max_length=2000)]


class AnalysisFacts(Model):
    cases: list[Application] = Field(default_factory=list)
    irrelevant: list[Irrelevant] = Field(default_factory=list)


class ScanWindow(Model):
    kind: Literal["cached", "explicit", "incremental", "full", "backfill"]
    since: str | None
    started_at: str
    completed_at: str
    before: str | None = None


class RunJob(Model):
    job_id: Identifier
    state: RunState
    scan_window: ScanWindow | None = None
    total_candidates: int | None = None
    new_candidates: int | None = None
    carried_unfinished: int | None = None
    analysis_candidates: int | None = None
    pending_proposal_ids: list[str] = Field(default_factory=list)
    error: str | None = None
    skip_reason: str | None = None


class TokenUsage(Model):
    input_tokens: int
    output_tokens: int
    total_tokens: int
    encoding: str | None
    method: str
    is_estimate: bool
    scope: str


class Trace(Model):
    trace_id: str
    tool: str
    status: Literal["success", "error"]
    duration_ms: float
    metrics: dict[str, int | float]
    token_usage: TokenUsage


class ToolMetadata(Model):
    trace: Trace | None = None
    trace_id: str | None = None


class SearchProgress(Model):
    state: Literal["queued", "running", "completed", "interrupted"]
    total: int
    succeeded: int
    failed: int
    remaining: int
    failed_job_ids: list[Identifier]
    skipped: int = 0
    skipped_job_ids: list[Identifier] = Field(default_factory=list)


class RunSummary(ToolMetadata):
    run_id: Identifier
    mode: Literal["updates", "reconcile", "cached"]
    results: list[RunJob]
    metrics: dict[str, int | float] = Field(default_factory=dict)
    ambiguous_rejection_policy: Literal["needs_attention", "fifo"] | None = None
    rejection_policy_version: int | None = None
    search_progress: SearchProgress | None = None


class WriteResult(Model):
    proposal_id: Identifier
    state: WriteState
    error: str | None = None
    replayed: bool | None = None
    recovered_after_error: bool | None = None
    error_code: str | None = None
    analysis_id: str | None = None
    analysis_state: (
        Literal["pending", "completed", "applied_unfinished", "format_changed"] | None
    ) = None
    analysis_error: ErrorInfo | None = None
