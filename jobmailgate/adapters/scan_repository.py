"""Account- and document-scoped discovery checkpoint storage."""

from dataclasses import dataclass
from typing import Iterable

from jobmailgate import store


@dataclass(frozen=True)
class ScanKey:
    source_id: str
    account: str
    job_id: str
    query_fingerprint: str


class ScanRepository:
    def record_candidates(self, key: ScanKey, candidate_ids: Iterable[str]) -> None:
        with store.connection(write=True) as con:
            con.executemany(
                "INSERT OR IGNORE INTO candidate_provenance VALUES(?,?,?,?,?)",
                [
                    (key.source_id, key.account, key.job_id, mid, store.now())
                    for mid in set(candidate_ids)
                ],
            )

    def discovered_ids(self, key: ScanKey, started_at: str) -> set[str]:
        """Headers persisted by one successful discovery call."""
        with store.connection() as con:
            return {
                row[0]
                for row in con.execute(
                    "SELECT message_id FROM header_candidates WHERE job_id=? AND discovered_at=?",
                    (key.job_id, started_at),
                )
            }

    def checkpoint(self, key: ScanKey) -> dict[str, object] | None:
        with store.connection() as con:
            row = con.execute(
                "SELECT scan_started_at,completed_at,lower_bound,candidate_count "
                "FROM discovery_checkpoints WHERE source_id=? AND account=? "
                "AND job_id=? AND query_fingerprint=?",
                (key.source_id, key.account, key.job_id, key.query_fingerprint),
            ).fetchone()
            return dict(row) if row else None

    def candidate_ids(self, key: ScanKey) -> set[str]:
        with store.connection() as con:
            return {
                row[0]
                for row in con.execute(
                    "SELECT message_id FROM candidate_provenance WHERE source_id=? "
                    "AND account=? AND job_id=?",
                    (key.source_id, key.account, key.job_id),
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
                "INSERT OR IGNORE INTO candidate_provenance VALUES(?,?,?,?,?)",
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
