import base64
import os
import re
from pathlib import Path
from typing import Any

from jobmailgate import config, matching, store, workbook
from jobmailgate.domain.errors import AuthorizationError


def service(interactive: bool = False) -> Any:
    from jobmailgate import clients

    if interactive:
        return _service(interactive=True)
    return clients.get("gmail", _service)


def _service(interactive: bool = False) -> Any:
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    config.AUTH.mkdir(parents=True, exist_ok=True)
    path = config.AUTH / "token.json"
    legacy = config.STATE / "token.json"
    if not path.exists() and legacy.exists():
        import shutil

        shutil.copy2(legacy, path)
    creds = (
        Credentials.from_authorized_user_file(str(path), config.SCOPES) if path.exists() else None  # type: ignore[no-untyped-call]
    )
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            path.write_text(creds.to_json(), encoding="utf-8")
        except RefreshError as exc:
            if not interactive:
                raise AuthorizationError(
                    "Gmail authorization expired or was revoked; run python -m jobmailgate auth"
                ) from exc
            creds = None
    if not creds or not creds.valid:
        if not interactive:
            raise AuthorizationError("Authorization required: run python -m jobmailgate auth")
        default_secret = config.AUTH / "credentials.json"
        if not default_secret.exists() and (config.STATE / "credentials.json").exists():
            default_secret = config.STATE / "credentials.json"
        secret = Path(os.getenv("GOOGLE_CLIENT_SECRET", str(default_secret)))
        creds = InstalledAppFlow.from_client_secrets_file(
            str(secret), config.SCOPES
        ).run_local_server(port=0)
        path.write_text(creds.to_json(), encoding="utf-8")
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def message_data(message: Any, fetch_part: Any = None) -> Any:
    bodies, attachments = [], []

    def walk(part: Any) -> Any:
        body = part.get("body", {})
        filename = part.get("filename", "")
        mime = part.get("mimeType", "")
        if (
            not filename
            and mime in ("text/plain", "text/html")
            and (body.get("data") or body.get("attachmentId"))
        ):
            data = body.get("data")
            if not data and fetch_part:
                data = fetch_part(message["id"], body["attachmentId"])
            if data:
                raw = base64.urlsafe_b64decode(data + "=" * (-len(data) % 4))
                content_type = next(
                    (
                        h.get("value", "")
                        for h in part.get("headers", [])
                        if h.get("name", "").casefold() == "content-type"
                    ),
                    "",
                )
                charset_match = re.search(r'charset\s*=\s*["\']?([\w.\-]+)', content_type, re.I)
                charset = charset_match.group(1) if charset_match else "utf-8"
                try:
                    text = raw.decode(charset, errors="replace")
                except LookupError:
                    text = raw.decode("utf-8", errors="replace")
                bodies.append({"mimeType": mime, "text": text})
        elif filename or body.get("attachmentId"):
            attachments.append({"filename": filename, "mimeType": mime, "size": body.get("size")})
        for child in part.get("parts", []):
            walk(child)

    payload = message.get("payload", {})
    walk(payload)
    return {
        "id": message["id"],
        "thread_id": message.get("threadId", ""),
        "internal_date": message.get("internalDate"),
        "label_ids": message.get("labelIds", []),
        "headers": payload.get("headers", []),
        "bodies": bodies,
        "attachments": attachments,
    }


def assess_pending(job: Any, other_jobs: Any) -> Any:
    import json

    counts = {"matched": 0, "ambiguous": 0, "excluded": 0}
    with store.connection(write=True) as con:
        rows = con.execute(
            "SELECT message_id,snapshot FROM messages WHERE job_id=? AND state='pending'",
            (job["id"],),
        ).fetchall()
        for row in rows:
            classification, signals = matching.classify(
                job, json.loads(row["snapshot"]), other_jobs
            )
            con.execute(
                "INSERT OR REPLACE INTO candidate_assessments VALUES(?,?,?,?,?,?)",
                (
                    job["id"],
                    row["message_id"],
                    classification,
                    json.dumps(signals, ensure_ascii=False),
                    matching.VERSION,
                    store.now(),
                ),
            )
            counts[classification] += 1
    store.audit("candidates_reassessed", job_id=job["id"], version=matching.VERSION, counts=counts)
    return counts


def search(
    job_id: str, offset: int = 0, limit: int = 50, only_unread: bool = False
) -> dict[str, Any]:
    # Import locally to keep the Gmail adapter and the agent workflow independent.
    from jobmailgate import agent_flow

    return agent_flow.search(job_id, offset, limit, only_unread)


def approved(job_id: str, since: Any = None, new_only: bool = False) -> list[dict[str, Any]]:
    import json

    job = workbook.job(job_id)
    with store.connection() as con:
        rows = con.execute(
            """SELECT message_id,case_id,snapshot FROM messages WHERE job_id=? AND state='approved'
            UNION SELECT a.message_id,a.case_id,h.metadata AS snapshot FROM agent_assignments a
            JOIN header_candidates h ON h.job_id=a.job_id AND h.message_id=a.message_id WHERE a.job_id=?
            AND NOT EXISTS (SELECT 1 FROM messages m WHERE m.job_id=a.job_id AND m.message_id=a.message_id AND m.state IN ('approved','rejected'))""",
            (job_id, job_id),
        ).fetchall()
        if new_only:
            seen = {
                (r["message_id"], r["case_id"])
                for r in con.execute(
                    "SELECT message_id,case_id FROM deliveries WHERE job_id=?", (job_id,)
                )
            }
            rows = [r for r in rows if (r["message_id"], r["case_id"]) not in seen]
    if since:
        rows = [
            r
            for r in rows
            if int(json.loads(r["snapshot"]).get("internal_date") or 0) >= int(since)
        ]
    if not rows:
        return []
    api = service().users().messages()
    result = []
    for row in rows:
        from jobmailgate import mail_cache

        msg = mail_cache.body(api, row["message_id"], message_data)
        msg["case_id"] = row["case_id"]
        msg["clean_body"] = matching.body_text(msg, job)
        if since and msg.get("internal_date") and int(msg["internal_date"]) < int(since):
            continue
        result.append(msg)
        store.audit("approved_read", job_id=job_id, message=msg)
    if result:
        with store.connection(write=True) as con:
            con.executemany(
                "INSERT OR REPLACE INTO deliveries VALUES(?,?,?,?)",
                [(job_id, msg["id"], msg["case_id"], store.now()) for msg in result],
            )
    return sorted(result, key=lambda x: int(x.get("internal_date") or 0))
