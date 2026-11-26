"""Structured evidence receipts: unchanged status does not mean unchanged facts."""

import json
from datetime import date
from typing import Any

from jobtracker import config, proposals, store
from jobtracker.adapters import sql

VERSION = 1


def validate(job_id: str, message_ids: list[str], facts_json: Any, history: Any) -> Any:
    if not isinstance(facts_json, str) or len(facts_json.encode("utf-8")) > 1024 * 1024:
        raise ValueError("facts_json must be a JSON object smaller than 1 MiB.")
    try:
        facts = json.loads(facts_json)
    except (ValueError, TypeError) as exc:
        raise ValueError(
            "Provide facts_json with cases and/or irrelevant message decisions."
        ) from exc
    if not isinstance(facts, dict) or set(facts) - {"cases", "irrelevant"}:
        raise ValueError("facts_json supports cases and irrelevant only.")
    cases, ignored = facts.get("cases", []), facts.get("irrelevant", [])
    if not isinstance(cases, list) or not isinstance(ignored, list):
        raise ValueError("cases and irrelevant must be arrays.")
    proposals.validate(job_id, {"cases": cases})
    covered, excluded = set(), set()
    with store.connection() as con:
        assigned = {r[0] for r in con.execute(sql.EVIDENCE_VALIDATE_SELECT, (job_id,))}
        assigned.update(r[0] for r in con.execute(sql.EVIDENCE_VALIDATE_SELECT_2, (job_id,)))
        read = {r[0] for r in con.execute(sql.EVIDENCE_VALIDATE_SELECT_3, (job_id,))}
        read.update(r[0] for r in con.execute(sql.EVIDENCE_VALIDATE_SELECT_4, (job_id,)))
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

    def sources(item: Any) -> Any:
        values = item.get("sources", [])
        if not values or not set(values) <= read:
            raise ValueError("Application facts require previously read, assigned sources.")
        covered.update(set(values) & set(message_ids))
        return set(values)

    def day(item: Any, field: Any) -> Any:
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
            or not item["date_unknown_reason"].strip()
        ):
            raise ValueError("An unknown date requires date_unknown_reason; never invent a date.")
        return value

    def record(cid: str, sheet: Any) -> Any:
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

    def check_sources(expected: Any, saved: Any) -> Any:
        actual = {s.strip() for s in (saved.get("Izvori") or "").split(",") if s.strip()}
        if not expected <= actual:
            raise ValueError("Known evidence sources have not been saved to the table.")

    def stored_text(value: Any) -> Any:
        # XLSX writes escape formula-like strings; compare their saved literal form.
        return (proposals.safe(value) if config.BACKEND == "xlsx" else value) or ""

    for item in cases:
        expected = sources(item)
        applied = day(item, "applied_date")
        saved = record(item["id"], "Prijave")
        if str(saved.get("Datum prijave") or "") != applied:
            raise ValueError(
                "Known application date is not saved; propose and apply metadata even when status is unchanged."
            )
        for key, column in (("status", "Status"), ("note", "Napomena")):
            if key in item and str(saved.get(column) or "") != stored_text(item[key]):
                raise ValueError(
                    f"Application {key} differs from the saved table; persist facts first."
                )
        check_sources(expected, saved)
        if not applied and item["date_unknown_reason"] not in (saved.get("Napomena") or ""):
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
                if key in stage and str(saved.get(column) or "") != stored_text(stage[key]):
                    raise ValueError(
                        f"Stage {key} differs from the saved table; persist facts first."
                    )
            check_sources(expected, saved)
            if not assigned_day and stage["date_unknown_reason"] not in (
                saved.get("Napomena") or ""
            ):
                raise ValueError("Save the unknown-date reason in the stage note.")
    if covered & excluded or covered | excluded != set(message_ids):
        raise ValueError(
            "Every selected message must be covered by saved application facts or an explicit irrelevant decision."
        )
    return facts
