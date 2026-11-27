"""Structured evidence receipts: unchanged status does not mean unchanged facts."""

import json
from collections.abc import Mapping
from datetime import date
from typing import cast

from jobmailgate import config, proposals, store
from jobmailgate.domain.records import AnalysisFactsInput, CaseInput, HistoryRow, ProposalInput

VERSION = 1


def validate(
    job_id: str, message_ids: list[str], facts_json: str, history: list[HistoryRow]
) -> AnalysisFactsInput:
    if not isinstance(facts_json, str) or len(facts_json.encode("utf-8")) > 1024 * 1024:
        raise ValueError("facts_json must be a JSON object smaller than 1 MiB.")
    try:
        parsed: object = json.loads(facts_json)
    except (ValueError, TypeError) as exc:
        raise ValueError(
            "Provide facts_json with cases and/or irrelevant message decisions."
        ) from exc
    if not isinstance(parsed, dict) or set(parsed) - {"cases", "irrelevant"}:
        raise ValueError("facts_json supports cases and irrelevant only.")
    raw: dict[str, object] = parsed
    cases, ignored = raw.get("cases", []), raw.get("irrelevant", [])
    if not isinstance(cases, list) or not isinstance(ignored, list):
        raise ValueError("cases and irrelevant must be arrays.")
    if any(not isinstance(item, dict) for item in cases):
        raise ValueError("Each application fact must be an object.")
    for item in cases:
        stages = item.get("stages", [])
        if not isinstance(stages, list) or any(not isinstance(stage, dict) for stage in stages):
            raise ValueError("Application stages must be an array of objects.")
    # Proposal validation checks case IDs, text, dates, source ownership and stage numbers.
    # The remaining evidence-specific fields are checked below before the result is returned.
    proposal = cast(ProposalInput, {"cases": cases})
    proposals.validate(job_id, proposal)
    typed_cases = cast(list[CaseInput], cases)
    for item in typed_cases:
        for dated in (item, *item.get("stages", [])):
            reason = dated.get("date_unknown_reason")
            if reason is not None and not isinstance(reason, str):
                raise ValueError("date_unknown_reason must be text or null.")
    covered: set[str] = set()
    excluded: set[str] = set()
    assigned, read = store.SQLiteRepository(config.STATE).get_evidence_sources(job_id)
    for decision in ignored:
        if (
            not isinstance(decision, dict)
            or set(decision) != {"message_id", "reason"}
            or not isinstance(decision["message_id"], str)
            or not isinstance(decision["reason"], str)
            or not decision["reason"].strip()
            or len(decision["reason"]) > 2000
        ):
            raise ValueError("Each irrelevant decision needs message_id and a nonempty reason.")
        mid = decision["message_id"]
        if mid not in message_ids or mid in excluded or mid in assigned:
            raise ValueError(
                "Irrelevant IDs must be unique selected messages, not assigned application sources."
            )
        excluded.add(mid)

    def sources(item: Mapping[str, object]) -> set[str]:
        values = item.get("sources", [])
        if (
            not isinstance(values, list)
            or not values
            or any(not isinstance(value, str) for value in values)
            or not set(values) <= read
        ):
            raise ValueError("Application facts require previously read, assigned sources.")
        covered.update(set(values) & set(message_ids))
        return set(values)

    def day(item: Mapping[str, object], field: str) -> str:
        if field not in item:
            raise ValueError(
                f"Explicit {field} is required; use empty text plus date_unknown_reason when unknown."
            )
        value = item[field]
        if not isinstance(value, str):
            raise ValueError(f"{field} must be an ISO date or empty text.")
        if value:
            date.fromisoformat(value)
        elif (
            not isinstance(item.get("date_unknown_reason"), str)
            or not str(item["date_unknown_reason"]).strip()
        ):
            raise ValueError("An unknown date requires date_unknown_reason; never invent a date.")
        return value

    def record(cid: str, sheet: str) -> dict[str, object]:
        matches = [
            r["values"]
            for r in history
            if r["sheet"] == sheet and r["values"].get("ID prijave") == cid
        ]
        if len(matches) != 1:
            raise ValueError(
                f"Application {cid} must have exactly one saved row in {sheet}; persist facts first."
            )
        return matches[0]

    def check_sources(expected: set[str], saved: dict[str, object]) -> None:
        source_text = saved.get("Izvori") or ""
        if not isinstance(source_text, str):
            raise ValueError("Saved evidence sources must be text.")
        actual = {s.strip() for s in source_text.split(",") if s.strip()}
        if not expected <= actual:
            raise ValueError("Known evidence sources have not been saved to the table.")

    def stored_text(value: object) -> object:
        # XLSX writes escape formula-like strings; compare their saved literal form.
        return (proposals.safe(value) if config.BACKEND == "xlsx" else value) or ""

    for item in typed_cases:
        expected = sources(item)
        applied = day(item, "applied_date")
        saved = record(item["id"], "Prijave")
        if str(saved.get("Datum prijave") or "") != applied:
            raise ValueError(
                "Known application date is not saved; propose and apply metadata even when status is unchanged."
            )
        for key, column in (("status", "Status"), ("note", "Napomena")):
            if key in item and str(saved.get(column) or "") != stored_text(item.get(key)):
                raise ValueError(
                    f"Application {key} differs from the saved table; persist facts first."
                )
        check_sources(expected, saved)
        if not applied and str(item["date_unknown_reason"]) not in str(saved.get("Napomena") or ""):
            raise ValueError("Save the unknown-date reason in the application note.")
        for stage in item.get("stages", []):
            expected = sources(stage)
            assigned_day = day(stage, "assigned_date")
            saved = record(item["id"], "Faza " + str(stage["number"]))
            if str(saved.get("Datum dodele") or "") != assigned_day:
                raise ValueError(
                    "Known stage date is not saved; persist the stage before completing analysis."
                )
            for key, column in (("description", "Opis"), ("note", "Napomena")):
                if key in stage and str(saved.get(column) or "") != stored_text(stage.get(key)):
                    raise ValueError(
                        f"Stage {key} differs from the saved table; persist facts first."
                    )
            check_sources(expected, saved)
            if not assigned_day and str(stage["date_unknown_reason"]) not in str(
                saved.get("Napomena") or ""
            ):
                raise ValueError("Save the unknown-date reason in the stage note.")
    if covered & excluded or covered | excluded != set(message_ids):
        raise ValueError(
            "Every selected message must be covered by saved application facts or an explicit irrelevant decision."
        )
    return cast(AnalysisFactsInput, raw)
