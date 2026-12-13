"""Account- and document-scoped discovery checkpoint storage."""

import json
from dataclasses import dataclass
from typing import Any, Iterable

from jobmailgate import store


@dataclass(frozen=True)
class ScanKey:
    source_id: str
    account: str
    job_id: str
    query_fingerprint: str

    def values(self) -> tuple[str, str, str, str]:
        return self.source_id, self.account, self.job_id, self.query_fingerprint


class ScanRepository:
    def history_gap(self, key: ScanKey) -> tuple[bool, int | None]:
        with store.connection() as con:
            row = con.execute(
                "SELECT before_ms FROM search_gaps WHERE source_id=? AND account=? "
                "AND job_id=? AND query_fingerprint=?",
                key.values(),
            ).fetchone()
            return (True, row[0]) if row is not None else (False, None)

    def record_gap(self, key: ScanKey, before_ms: int | None = None) -> None:
        with store.connection(write=True) as con:
            con.execute(
                "INSERT INTO search_gaps VALUES(?,?,?,?,?) ON CONFLICT DO UPDATE SET "
                "before_ms=coalesce(excluded.before_ms,search_gaps.before_ms)",
                (*key.values(), before_ms),
            )

    def clear_gap(self, key: ScanKey) -> None:
        with store.connection(write=True) as con:
            con.execute(
                "DELETE FROM search_gaps WHERE source_id=? AND account=? AND job_id=? "
                "AND query_fingerprint=?",
                key.values(),
            )

    def headers(self, key: ScanKey, only_unread: bool = False) -> list[dict[str, Any]]:
        with store.connection() as con:
            rows = con.execute(
                "SELECT p.header,p.read_at,p.assigned_case_id FROM candidate_provenance p "
                "WHERE p.source_id=? AND p.account=? AND p.job_id=? AND p.header IS NOT NULL "
                "AND (NOT ? OR p.read_at IS NULL) AND NOT EXISTS "
                "(SELECT 1 FROM messages m WHERE m.job_id=p.job_id AND m.message_id=p.message_id "
                "AND m.state='rejected') "
                "ORDER BY CAST(json_extract(p.header,'$.metadata.internal_date') AS INTEGER),p.message_id",
                (key.source_id, key.account, key.job_id, only_unread),
            ).fetchall()
        return [
            {k: v for k, v in json.loads(row["header"]).items() if k != "source"}
            | {"read_at": row["read_at"], "assigned_case_id": row["assigned_case_id"]}
            for row in rows
        ]

    def record_reads(self, key: ScanKey, ids: Iterable[str]) -> None:
        with store.connection(write=True) as con:
            con.executemany(
                "UPDATE candidate_provenance SET read_at=? WHERE source_id=? AND account=? AND job_id=? AND message_id=?",
                [(store.now(), key.source_id, key.account, key.job_id, mid) for mid in ids],
            )

    def checkpoint(self, key: ScanKey) -> dict[str, object] | None:
        with store.connection() as con:
            row = con.execute(
                "SELECT scan_started_at,completed_at,lower_bound,candidate_count "
                "FROM discovery_checkpoints WHERE source_id=? AND account=? "
                "AND job_id=? AND query_fingerprint=?",
                (key.source_id, key.account, key.job_id, key.query_fingerprint),
            ).fetchone()
            return dict(row) if row else None

    def candidate_ids(self, key: ScanKey, *, require_header: bool = False) -> set[str]:
        with store.connection() as con:
            return {
                row[0]
                for row in con.execute(
                    "SELECT message_id FROM candidate_provenance WHERE source_id=? "
                    "AND account=? AND job_id=? AND (NOT ? OR header IS NOT NULL)",
                    (key.source_id, key.account, key.job_id, require_header),
                )
            }

    def save_success(
        self,
        key: ScanKey,
        *,
        scan_started_at: str,
        lower_bound: str | None,
        candidate_ids: Iterable[str],
    ) -> None:
        """Persist provenance and advance the cursor in the same transaction."""
        ids = set(candidate_ids)
        with store.connection(write=True) as con:
            con.executemany(
                "INSERT OR IGNORE INTO candidate_provenance(source_id,account,job_id,message_id,discovered_at) VALUES(?,?,?,?,?)",
                [(key.source_id, key.account, key.job_id, mid, store.now()) for mid in ids],
            )
            con.execute(
                "INSERT INTO discovery_checkpoints VALUES(?,?,?,?,?,?,?,?) "
                "ON CONFLICT(source_id,account,job_id,query_fingerprint) DO UPDATE SET "
                "scan_started_at=excluded.scan_started_at,completed_at=excluded.completed_at,"
                "lower_bound=excluded.lower_bound,candidate_count=excluded.candidate_count "
                "WHERE excluded.scan_started_at>=discovery_checkpoints.scan_started_at",
                (
                    key.source_id,
                    key.account,
                    key.job_id,
                    key.query_fingerprint,
                    scan_started_at,
                    store.now(),
                    lower_bound,
                    len(ids),
                ),
            )
