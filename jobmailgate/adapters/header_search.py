"""Header-only Gmail discovery. Functions in this module never read message bodies."""

import re
from collections import defaultdict
from datetime import date, datetime, timezone
from email.utils import getaddresses
from typing import Any

from googleapiclient.errors import HttpError

from jobmailgate import mail_cache, matching, metrics
from jobmailgate.domain.records import ActiveCatalogRow
from jobmailgate.domain.windows import gmail_after

HEADERS = ["From", "To", "Cc", "Subject", "Date", "Message-ID", "In-Reply-To", "References"]

# Only terminal geographic/legal qualifiers are removable. A two-word brand
# such as Field Materials or Brainbase Labs must not become an arbitrary word.
COMPANY_QUALIFIERS = (
    "United Kingdom",
    "United States",
    "Serbia",
    "Srbija",
    "Romania",
    "Italia",
    "Italy",
    "Germany",
    "Deutschland",
    "Belgrade",
    "Beograd",
    "UK",
    "USA",
    "GmbH",
    "Srl",
    "S.r.l.",
    "LLC",
    "Ltd",
    "Limited",
    "Inc",
    "a.d.",
    "d.o.o.",
)
GENERIC_COMPANIES = {
    "the",
    "ai",
    "bank",
    "software",
    "engineering",
    "technology",
    "technologies",
    "digital",
    "group",
    "solutions",
    "global",
}


def _phrase(value: Any) -> str:
    # Gmail query syntax cannot be supplied by the agent or by workbook text.
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s.\-]", " ", value or "", flags=re.UNICODE)).strip()


def company_names(job: Any) -> Any:
    """Derive bounded name variants from the catalog, never caller-supplied queries."""
    original = _phrase(job.get("company", ""))
    result = [original] if original else []
    current = original
    while current:
        shortened = current
        for suffix in sorted(COMPANY_QUALIFIERS, key=len, reverse=True):
            match = re.search(
                r"[\s.]+(?:" + re.escape(suffix.rstrip(".")) + r")\.?$", current, re.I
            )
            if match:
                shortened = current[: match.start()].strip(" .-")
                break
        if shortened == current:
            break
        if (
            len(shortened) < 3
            or shortened.casefold() in GENERIC_COMPANIES
            or not any(c.isalpha() for c in shortened)
        ):
            break
        result.append(shortened)
        current = shortened
    return list(dict.fromkeys(result))


def queries(
    job: Any, start_date: str = "", since_ms: int | None = None, before_ms: int | None = None
) -> Any:
    """Build header-scoped Gmail searches from the workbook, never role-only."""
    company = _phrase(job.get("company", ""))
    role = _phrase(job.get("title", ""))
    if len(company) < 3:
        raise ValueError("Company name is too short for scoped header discovery.")
    if start_date:
        date.fromisoformat(start_date)
    initial_ms = (
        int(
            datetime.combine(
                date.fromisoformat(start_date), datetime.min.time(), timezone.utc
            ).timestamp()
            * 1000
        )
        if start_date
        else None
    )
    boundary = since_ms if since_ms is not None else initial_ms
    suffix = " after:" + str(gmail_after(boundary)) if boundary is not None else ""
    if before_ms is not None:
        suffix += " before:" + str((before_ms + 999) // 1000)
    result = []
    for name in company_names(job):
        if len(role) >= 3:
            result.append(f'subject:"{role}" from:"{name}"{suffix}')
        result += [f'subject:"{name}"{suffix}', f'from:"{name}"{suffix}', f'to:"{name}"{suffix}']
        compact = re.sub(r"[^a-z0-9]", "", name.casefold())
        if len(compact) >= 4 and compact != name.casefold():
            result += [f'from:"{compact}"{suffix}', f'to:"{compact}"{suffix}']
    result += [
        f'subject:"{identifier}"{suffix}'
        for identifier in matching.job_identifiers(job.get("url", ""))
    ]
    return list(dict.fromkeys(result))


def query_audiences(entries: list[ActiveCatalogRow]) -> dict[str, frozenset[str]]:
    """Identify which selected jobs would independently issue each catalog clause."""
    owners: dict[str, set[str]] = defaultdict(set)
    for job in entries:
        try:
            clauses = queries(job)
        except ValueError:
            # The normal per-job path reports invalid catalog entries.
            continue
        for clause in clauses:
            owners[clause].add(job["id"])
    return {clause: frozenset(ids) for clause, ids in owners.items()}


def _grouped_query(clauses: tuple[str, ...]) -> str:
    if len(clauses) == 1:
        return clauses[0]
    return "{" + " ".join(f"({clause})" for clause in clauses) + "}"


def _query_groups(
    planned: list[str], audiences: dict[str, frozenset[str]] | None
) -> list[tuple[str, ...]]:
    if audiences is None:
        return [(query,) for query in planned]
    buckets: dict[tuple[frozenset[str], str], list[str]] = defaultdict(list)
    groups: list[tuple[str, ...]] = []
    for query in planned:
        base = re.sub(r"(?: (?:after|before):-?\d+)+$", "", query)
        audience = audiences.get(base)
        if audience is None:
            groups.append((query,))
        else:
            buckets[audience, query[len(base) :]].append(query)
    for bucket in buckets.values():
        group: tuple[str, ...] = ()
        for query in sorted(bucket):
            proposed = (*group, query)
            if group and (len(proposed) > 8 or len(_grouped_query(proposed).encode()) > 1800):
                groups.append(group)
                group = ()
            group = (*group, query)
        if group:
            groups.append(group)
    return groups


def _matching_ids(users_api: Any, query: str) -> list[str]:
    seen: dict[str, None] = {}
    page = None
    while True:
        with metrics.measure("gmail_query"):
            metrics.add("gmail_query_requests")
            result = metrics.response_size(
                users_api.messages()
                .list(
                    userId="me",
                    q=query + " -in:drafts",
                    includeSpamTrash=False,
                    pageToken=page,
                    maxResults=100,
                )
                .execute()
            )
        for message in result.get("messages", []):
            seen[message["id"]] = None
        page = result.get("nextPageToken")
        if not page:
            return list(seen)


def _group_ids(users_api: Any, clauses: tuple[str, ...]) -> list[str]:
    try:
        return _matching_ids(users_api, _grouped_query(clauses))
    except HttpError as error:
        if len(clauses) == 1 or error.resp.status not in {400, 414}:
            raise
        metrics.add("gmail_group_fallbacks")
        return list(
            dict.fromkeys(mid for query in clauses for mid in _matching_ids(users_api, query))
        )


def metadata(message: Any) -> Any:
    """Allow-list metadata; ignore Gmail snippet and any accidental body payload."""
    allowed = {name.casefold() for name in HEADERS}
    headers = [
        {"name": h["name"], "value": h["value"]}
        for h in message.get("payload", {}).get("headers", [])
        if h.get("name", "").casefold() in allowed and "value" in h
    ]
    return {
        "id": message["id"],
        "thread_id": message.get("threadId", ""),
        "internal_date": message.get("internalDate"),
        "label_ids": message.get("labelIds", []),
        "headers": headers,
    }


def classify(job: Any, message: Any, other_jobs: Any = (), approved_threads: Any = ()) -> Any:
    """Rank header-only evidence. A potential match never means proof of relevance."""
    fields: dict[str, Any] = {}
    for header in message.get("headers", []):
        fields.setdefault(header.get("name", "").casefold(), []).append(header.get("value", ""))
    subject = " ".join(fields.get("subject", []))
    correspondents = " ".join(sum((fields.get(k, []) for k in ("from", "to", "cc")), []))
    names = company_names(job)
    matched_name = next(
        (name for name in names if matching.contains_phrase(subject + " " + correspondents, name)),
        "",
    )
    company = bool(matched_name)
    # Allow a company like "Argo 34" to match the domain argo34.com.
    addresses = getaddresses([correspondents])
    domains = [address.rsplit("@", 1)[-1].casefold() for _, address in addresses if "@" in address]
    corporate_domain = any(
        len(compact) >= 3
        and any(compact == re.sub(r"[^a-z0-9]", "", domain.split(".")[0]) for domain in domains)
        for compact in (re.sub(r"[^a-z0-9]", "", name.casefold()) for name in names)
    )
    company = company or corporate_domain
    role = matching.contains_phrase(subject, job.get("title", ""))
    ids = matching.job_identifiers(job.get("url", ""))
    identifier = any(re.search(r"(?<!\d)" + re.escape(value) + r"(?!\d)", subject) for value in ids)
    thread = bool(message.get("thread_id") and message["thread_id"] in approved_threads)
    other_role = False
    same_title_ad = False
    for other in other_jobs:
        if other.get("id") == job.get("id") or matching.normalized(
            other.get("company", "")
        ) != matching.normalized(job.get("company", "")):
            continue
        other_title = other.get("title", "")
        if matching.normalized(other_title) == matching.normalized(job.get("title", "")):
            same_title_ad = True
        elif len(matching.normalized(other_title)) >= 10 and matching.contains_phrase(
            subject, other_title
        ):
            other_role = True
    promotional = bool(matching._PROMOTIONAL_SUBJECT.search(subject))
    signals: dict[str, Any] = {
        "company": company,
        "role": role,
        "ad_identifier": identifier,
        "approved_thread": thread,
        "other_role": other_role,
        "same_title_other_ads": same_title_ad,
        "promotional_subject": promotional,
    }
    if matched_name and matched_name != names[0]:
        signals["company_alias"] = matched_name
    if promotional:
        verdict = (
            "ambiguous"
            if company
            and re.search(r"\b(?:application|applied|interview|prijav[aeiou])\b", subject, re.I)
            else "excluded"
        )
    elif thread or identifier or (company and role):
        verdict = "ambiguous" if other_role or (same_title_ad and not identifier) else "matched"
    elif company:
        verdict = "ambiguous"
    else:
        verdict = "excluded"
    return verdict, signals


def discover(
    users_api: Any,
    job: Any,
    other_jobs: Any = (),
    approved_threads: Any = (),
    start_date: str = "",
    query_cache: Any = None,
    thread_cache: Any = None,
    cache_metadata: bool = False,
    since_ms: int | None = None,
    audiences: dict[str, frozenset[str]] | None = None,
    before_ms: int | None = None,
) -> Any:
    """Find candidates using metadata only; callers decide how/when to expose them."""
    planned = queries(job, start_date, since_ms, before_ms)
    known = set()
    local_metadata: dict[str, Any] = {}
    candidates = []
    low_confidence = 0
    query_cache = {} if query_cache is None else query_cache
    thread_cache = {} if thread_cache is None else thread_cache

    def consider(raw: Any, source: Any) -> Any:
        nonlocal low_confidence
        if raw["id"] in known:
            return
        known.add(raw["id"])
        metrics.add("gmail_headers_considered")
        item = metadata(raw)
        if before_ms is not None and (
            not item.get("internal_date") or int(item["internal_date"]) >= before_ms
        ):
            return
        if since_ms is not None:
            if not item.get("internal_date") or int(item["internal_date"]) < since_ms:
                return
        if any(label in item["label_ids"] for label in ("DRAFT", "SPAM", "TRASH")):
            return
        if since_ms is None and start_date and item.get("internal_date"):
            actual = datetime.fromtimestamp(int(item["internal_date"]) / 1000, timezone.utc).date()
            if actual < date.fromisoformat(start_date):
                return
        verdict, signals = classify(job, item, other_jobs, approved_threads)
        if verdict == "excluded":
            # The query is still scoped to the workbook job. Let the agent decide
            # whether a weak or promotional-looking header is actually relevant.
            low_confidence += 1
            verdict = "low_confidence"
        candidates.append(
            {"metadata": item, "classification": verdict, "signals": signals, "source": source}
        )

    for clauses in _query_groups(planned, audiences):
        key = _grouped_query(clauses)
        if key in query_cache:
            metrics.add("query_cache_hits")
            for raw in query_cache[key]:
                consider(raw, "header_query")
            continue
        query_results = []
        for message_id in _group_ids(users_api, clauses):
            raw = local_metadata.get(message_id)
            if raw is None and cache_metadata:
                raw = mail_cache.get(message_id, "metadata")
            if raw is None:
                with metrics.measure("gmail_metadata"):
                    metrics.add("gmail_metadata_requests")
                    raw = metrics.response_size(
                        users_api.messages()
                        .get(
                            userId="me",
                            id=message_id,
                            format="metadata",
                            metadataHeaders=HEADERS,
                        )
                        .execute()
                    )
                raw = {
                    k: v
                    for k, v in raw.items()
                    if k in ("id", "threadId", "internalDate", "labelIds", "payload")
                }
                raw["payload"] = {"headers": metadata(raw)["headers"]}
                if cache_metadata:
                    mail_cache.put(message_id, "metadata", raw)
            local_metadata[message_id] = raw
            # Current query membership, rather than cached labels, establishes visibility.
            raw = dict(
                raw,
                labelIds=[
                    x for x in raw.get("labelIds", []) if x not in ("DRAFT", "SPAM", "TRASH")
                ],
            )
            query_results.append(raw)
            consider(raw, "header_query")
        query_cache[key] = query_results
    for thread_id in approved_threads:
        if thread_id in thread_cache:
            thread = thread_cache[thread_id]
        else:
            with metrics.measure("gmail_metadata"):
                metrics.add("gmail_thread_requests")
                thread = metrics.response_size(
                    users_api.threads().get(userId="me", id=thread_id, format="minimal").execute()
                )
            thread_cache[thread_id] = thread
        for msg in thread.get("messages", []):
            if any(label in msg.get("labelIds", []) for label in ("DRAFT", "SPAM", "TRASH")):
                continue
            raw = mail_cache.get(msg["id"], "metadata") if cache_metadata else None
            if raw is None:
                with metrics.measure("gmail_metadata"):
                    metrics.add("gmail_metadata_requests")
                    raw = metrics.response_size(
                        users_api.messages()
                        .get(userId="me", id=msg["id"], format="metadata", metadataHeaders=HEADERS)
                        .execute()
                    )
                raw = {
                    k: v
                    for k, v in raw.items()
                    if k in ("id", "threadId", "internalDate", "labelIds", "payload")
                }
                raw["payload"] = {"headers": metadata(raw)["headers"]}
                if cache_metadata:
                    mail_cache.put(msg["id"], "metadata", raw)
            consider(
                dict(raw, labelIds=msg.get("labelIds", raw.get("labelIds", []))), "approved_thread"
            )
    candidates.sort(key=lambda item: int(item["metadata"].get("internal_date") or 0))
    return {"candidates": candidates, "low_confidence_count": low_confidence, "queries": planned}
