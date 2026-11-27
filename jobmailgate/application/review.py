"""Review queries and manual corrections shared by entrypoints."""

import json
import re
import uuid
from datetime import datetime, timezone
from typing import Any

from jobmailgate import matching, runs, store, workbook
from jobmailgate.adapters import review_repository


def status(job_id: str, run_id: str = "") -> dict[str, Any]:
    """Return pending/approved counts, cases, and last successful scan, not pending contents."""
    runs.call(run_id, job_id, workbook.job, job_id)
    return review_repository.status(job_id, matching.VERSION)


def context(selected_id: Any = None, show_excluded: bool = False) -> Any:
    catalog, inactive = workbook.refresh()
    all_jobs: list[dict[str, Any]] = [dict(job) for job in catalog]
    with review_repository.review_snapshot() as snapshot:
        visible_ids = snapshot.visible_job_ids()
        choices = [j for j in all_jobs if j["id"] in visible_ids]
        selected_id = selected_id or (choices[0]["id"] if choices else None)
        if selected_id and not any(j["id"] == selected_id for j in choices):
            raise ValueError("Unknown selected job")
        jobs = [j for j in choices if j["id"] == selected_id]
        for job in jobs:
            details = snapshot.context_details(job["id"])
            message_rows = details.pop("message_rows")
            job.update(details)
            job["messages"] = []
            for r in message_rows:
                msg = json.loads(r["snapshot"])
                headers = {h["name"].lower(): h["value"] for h in msg.get("headers", [])}
                msg.update(
                    state=r["state"],
                    case_id=r["case_id"],
                    subject=headers.get("subject", "(bez naslova)"),
                    from_=headers.get("from", ""),
                    date=headers.get("date", ""),
                )
                classification, signals = (
                    (r["classification"], json.loads(r["signals"]))
                    if r["classification"] and r["version"] == matching.VERSION
                    else matching.classify(job, msg, all_jobs)
                )
                if r["state"] == "approved" and classification == "excluded":
                    classification = "ambiguous"
                msg["clean_body"] = matching.body_text(msg, job)
                msg["classification"] = classification
                msg["match_label"] = {
                    "matched": "Oglas i rola se podudaraju",
                    "ambiguous": "Potrebna provera",
                    "excluded": "Nije utvrđena veza",
                }[classification]
                reasons = []
                if signals.get("company"):
                    reasons.append("pominje firmu")
                if signals.get("role"):
                    reasons.append("pominje naziv role")
                if signals.get("ad_identifier"):
                    reasons.append("sadrži identifikator oglasa")
                if signals.get("other_roles") or signals.get("different_ad_id"):
                    reasons.append("može se odnositi na drugi oglas ili rolu")
                if signals.get("same_title_other_ads") and not signals.get("ad_identifier"):
                    reasons.append("više oglasa ima isti naziv role")
                if signals.get("approved_thread"):
                    reasons.append("poruka je u odobrenoj prepisci")
                msg["reason"] = (
                    ", ".join(reasons) or "nema prepoznate firme, role ni identifikatora"
                )
                msg["state_label"] = {
                    "pending": "čeka odluku",
                    "approved": "odobreno",
                    "rejected": "odbijeno",
                }.get(r["state"], r["state"])
                job["messages"].append(msg)
            thread_cases: dict[str, set[str]] = {}
            for m in job["messages"]:
                if m["state"] == "approved" and m["case_id"]:
                    thread_cases.setdefault(m["thread_id"], set()).add(m["case_id"])
            thread_dates: dict[str, str] = {}
            for m in job["messages"]:
                if m.get("internal_date"):
                    day = (
                        datetime.fromtimestamp(int(m["internal_date"]) / 1000, timezone.utc)
                        .date()
                        .isoformat()
                    )
                    thread_dates.setdefault(m["thread_id"], day)
            anchors: list[int] = []
            for m in job["messages"]:
                if m["classification"] == "excluded" or not m.get("internal_date"):
                    continue
                subject = m["subject"].casefold()
                if re.search(
                    r"application (?:was sent|sent|received|submitted)|thanks for applying|thank you for applying|prijava (?:poslata|primljena)",
                    subject,
                ):
                    timestamp = int(m["internal_date"])
                    if not anchors or timestamp - anchors[-1] > 21 * 86400000:
                        anchors.append(timestamp)
            for m in job["messages"]:
                candidates = thread_cases.get(m["thread_id"], set())
                m["suggested_case"] = (
                    next(iter(candidates)) if len(candidates) == 1 and not m["case_id"] else None
                )
                prior = [anchor for anchor in anchors if anchor <= int(m.get("internal_date") or 0)]
                if prior and not m["case_id"] and not m["suggested_case"]:
                    anchor_date = (
                        datetime.fromtimestamp(prior[-1] / 1000, timezone.utc).date().isoformat()
                    )
                    m["suggested_label"] = "Prijava " + anchor_date
                else:
                    m["suggested_label"] = (
                        (
                            "Prepiska "
                            + thread_dates.get(m["thread_id"], "")
                            + " "
                            + m["thread_id"][-6:]
                        )
                        if not m["case_id"] and not m["suggested_case"]
                        else ""
                    )
            job["messages"].sort(
                key=lambda msg: (
                    msg["classification"] == "excluded",
                    int(msg.get("internal_date") or 0),
                )
            )
            job["excluded_count"] = sum(
                msg["classification"] == "excluded" for msg in job["messages"]
            )
            if not show_excluded:
                job["messages"] = [
                    msg
                    for msg in job["messages"]
                    if msg["classification"] != "excluded" or msg["state"] == "approved"
                ]
    return dict(
        jobs=jobs,
        choices=choices,
        identity_options=all_jobs,
        selected_id=selected_id,
        show_excluded=show_excluded,
        inactive=inactive,
    )


def correct(job_id: str, form: Any) -> Any:
    workbook.job(job_id)
    with review_repository.review_transaction() as transaction:
        rows, existing = transaction.messages_and_cases(job_id)
        new_cases = {}
        for message_id in rows:
            action = form.get("action_" + message_id, "keep")
            if action == "keep":
                continue
            if action not in ("approve", "reject"):
                raise ValueError("Invalid review decision")
            case_id = None
            if action == "approve":
                case_id = form.get("case_" + message_id, "")
                label = form.get("new_" + message_id, "").strip()
                if case_id and case_id not in existing:
                    raise ValueError("Invalid review decision")
                if not case_id and label:
                    if len(label) > 120:
                        raise ValueError("Invalid review decision")
                    if label not in new_cases:
                        new_cases[label] = uuid.uuid4().hex
                        transaction.create_case(job_id, new_cases[label], label)
                    case_id = new_cases[label]
                if not case_id:
                    raise ValueError("Each approved email must have an application.")
            transaction.save_decision(job_id, message_id, action, case_id)
            store.audit(
                "review_decision",
                job_id=job_id,
                message_id=message_id,
                action=action,
                case_id=case_id,
            )
    return None
