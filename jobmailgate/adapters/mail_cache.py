"""Account-scoped originals. Callers must authorize message IDs before cache access."""

import hashlib
import json
from typing import Any

from jobmailgate import config, metrics, store


def account_key() -> str:
    path = config.AUTH / "token.json"
    if not path.exists():
        path = config.STATE / "token.json"
    if path.exists():
        token = json.loads(path.read_text(encoding="utf-8"))
        identity = [token.get("client_id"), token.get("refresh_token") or token.get("token")]
    else:
        # Supports injected API clients in offline tests; never logs credentials.
        identity = [str(config.AUTH.resolve())]
    return hashlib.sha256(json.dumps(identity).encode()).hexdigest()


def get(message_id: str, kind: Any) -> Any:
    if kind not in ("metadata", "body"):
        raise ValueError("Invalid cache field")
    with store.connection() as con:
        row = con.execute(
            f"SELECT {kind} FROM mail_cache WHERE account=? AND message_id=?",
            (account_key(), message_id),
        ).fetchone()
    if row and row[kind]:
        metrics.add(kind + "_cache_hits")
        return json.loads(row[kind])


def put(message_id: str, kind: Any, value: Any) -> Any:
    if kind not in ("metadata", "body"):
        raise ValueError("Invalid cache field")
    with store.connection(write=True) as con:
        con.execute(
            f"INSERT INTO mail_cache(account,message_id,{kind}) VALUES(?,?,?) "
            f"ON CONFLICT(account,message_id) DO UPDATE SET {kind}=excluded.{kind}",
            (account_key(), message_id, json.dumps(value, ensure_ascii=False)),
        )


def body(endpoint: Any, message_id: str, decoder: Any) -> Any:
    result = get(message_id, "body")
    if result is None:
        with metrics.measure("gmail_body"):
            metrics.add("gmail_body_requests")
            raw = metrics.response_size(
                endpoint.get(userId="me", id=message_id, format="full").execute()
            )
            result = decoder(
                raw,
                lambda mid, aid: (
                    endpoint.attachments().get(userId="me", messageId=mid, id=aid).execute()["data"]
                ),
            )
        put(message_id, "body", result)
    return result
