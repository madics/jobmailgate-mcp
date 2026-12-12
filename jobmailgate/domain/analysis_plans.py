"""Inputs and patch semantics for durable review analysis."""

import json
import uuid
from typing import Annotated, Any

from pydantic import Field, model_validator

from .models import AnalysisFacts, Identifier, Model, Proposal
from .records import HistoryRow


class CaseAssignment(Model):
    case_id: Identifier | None = None
    case_key: Identifier | None = None
    label: Annotated[str, Field(max_length=120)] = ""
    message_ids: list[Identifier] = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def valid_target(self) -> "CaseAssignment":
        if bool(self.case_key) == bool(self.case_id):
            raise ValueError("Specify one of case_id and case_key.")
        if self.case_key and not self.label.strip():
            raise ValueError("A new application key requires a label.")
        return self


class AnalysisItem(Model):
    request_id: Identifier
    job_id: Identifier
    message_ids: list[Identifier] = Field(min_length=1, max_length=500)
    assignments: list[CaseAssignment] = Field(default_factory=list, max_length=500)
    facts: AnalysisFacts
    changes: Proposal | None = None
    note: Annotated[str, Field(max_length=4000)] = ""

    @model_validator(mode="after")
    def valid_selection(self) -> "AnalysisItem":
        chosen = set(self.message_ids)
        assigned = [mid for assignment in self.assignments for mid in assignment.message_ids]
        if len(chosen) != len(self.message_ids):
            raise ValueError("Selected messages must be unique.")
        if len(set(assigned)) != len(assigned) or not set(assigned) <= chosen:
            raise ValueError("Assignments must use unique selected messages.")
        keys = [assignment.case_key for assignment in self.assignments if assignment.case_key]
        if len(set(keys)) != len(keys):
            raise ValueError("New application keys must be unique within an item.")
        return self

    def fingerprint_input(self) -> str:
        return json.dumps(
            self.model_dump(mode="json", exclude_unset=True),
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        )


def case_identifier(analysis_id: str, key: str) -> str:
    return uuid.uuid5(uuid.UUID(hex=analysis_id), key).hex


CASE_FIELDS = {"applied_date": "Datum prijave", "status": "Status", "note": "Napomena"}
STAGE_FIELDS = {"assigned_date": "Datum dodele", "description": "Opis", "note": "Napomena"}


def _stored_fields(values: dict[str, object], names: dict[str, str]) -> dict[str, Any]:
    fields = {key: str(values.get(column) or "") for key, column in names.items()}
    return {
        **fields,
        "sources": [x.strip() for x in str(values.get("Izvori") or "").split(",") if x.strip()],
    }


def merge_changes(proposal: Proposal, history: list[HistoryRow]) -> dict[str, Any]:
    """Complete each changed case and phase from the saved row before staging it."""
    payload = proposal.model_dump(mode="json", exclude_unset=True)
    saved_cases: dict[str, dict[str, Any]] = {}
    saved_stages: dict[str, dict[int, dict[str, Any]]] = {}
    for row in history:
        values = row["values"]
        case_id = str(values.get("ID prijave") or "")
        if row["sheet"] == "Prijave":
            saved_cases[case_id] = _stored_fields(values, CASE_FIELDS)
        elif row["sheet"].startswith("Faza ") and row["sheet"][5:].isdigit():
            number = int(row["sheet"][5:])
            saved_stages.setdefault(case_id, {})[number] = {
                "number": number,
                **_stored_fields(values, STAGE_FIELDS),
            }
    merged = []
    for case in payload.get("cases", []):
        case_id = case["id"]
        stages = saved_stages.get(case_id, {}).copy()
        for phase in case.get("stages", []):
            number = phase["number"]
            stages[number] = {**stages.get(number, {}), **phase}
        merged.append(
            {
                **saved_cases.get(case_id, {}),
                **case,
                "stages": [stages[number] for number in sorted(stages)],
            }
        )
    return {**payload, "cases": merged}
