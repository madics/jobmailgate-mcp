import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import patch

from jobmailgate import config, store
from jobmailgate.adapters.scan_repository import ScanKey, ScanRepository


@contextmanager
def opened(path):
    with closing(sqlite3.connect(path)) as con:
        with con:
            yield con


class Migrations(unittest.TestCase):
    def test_scoped_checkpoints_do_not_adopt_legacy_provenance(self):
        self.legacy()
        store.initialize()
        repository = ScanRepository()
        key = ScanKey("document", "account", "job", "query-v1")
        other = ScanKey("document", "another-account", "job", "query-v1")
        self.assertIsNone(repository.checkpoint(key))
        self.assertEqual(repository.candidate_ids(key), set())
        repository.save_success(
            key, scan_started_at="2026-01-01T00:00:00+00:00", lower_bound=None, candidate_ids=["m1"]
        )
        self.assertEqual(repository.candidate_ids(key), {"m1"})
        self.assertIsNone(repository.checkpoint(other))
        self.assertEqual(repository.candidate_ids(other), set())
        repository.save_success(
            key, scan_started_at="2025-01-01T00:00:00+00:00", lower_bound=None, candidate_ids=[]
        )
        self.assertEqual(repository.checkpoint(key)["scan_started_at"], "2026-01-01T00:00:00+00:00")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name)
        context = patch.object(config, "STATE", self.state)
        context.start()
        self.addCleanup(context.stop)

    def legacy(self):
        with opened(self.state / "state.sqlite3") as con:
            con.executescript(store.SCHEMA)
            con.execute("INSERT INTO cases VALUES('case','job','Original label','date')")
            con.execute(
                "INSERT INTO proposals VALUES('proposal','job','{}','hash','pending','date')"
            )
            con.execute(
                "INSERT INTO write_batches VALUES('batch','document','[]','{}','{}','uncertain','trace','date')"
            )
            con.execute(
                "INSERT INTO analysis_results VALUES('job','message','no_change','original note','run','date','')"
            )

    def test_legacy_is_backed_up_and_preserved(self):
        self.legacy()
        backup = store.initialize()
        self.assertTrue(backup.is_file())
        with opened(backup) as con:
            self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0], 0)
            self.assertEqual(con.execute("SELECT label FROM cases").fetchone()[0], "Original label")
        with store.connection() as con:
            self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0], store.SCHEMA_VERSION)
            self.assertEqual(con.execute("SELECT state FROM proposals").fetchone()[0], "pending")
            self.assertEqual(
                con.execute("SELECT outcome FROM write_batches").fetchone()[0], "uncertain"
            )
            self.assertEqual(con.execute("SELECT account FROM analysis_results").fetchone()[0], "")
        self.assertIsNone(store.initialize())
        self.assertEqual(len(list((self.state / "database-backups").glob("*.sqlite3"))), 1)

    def test_accounts_have_independent_analysis_results(self):
        store.initialize()
        with store.connection(write=True) as con:
            for account in ["first", "second"]:
                con.execute(
                    "INSERT INTO analysis_results VALUES(?,?,?,?,?,?,?)",
                    ("job", "message", "no_change", "", "run", "date", account),
                )
        with store.connection() as con:
            self.assertEqual(con.execute("SELECT count(*) FROM analysis_results").fetchone()[0], 2)

    def test_failed_migration_rolls_back(self):
        self.legacy()

        def fail(con):
            con.execute("CREATE TABLE must_rollback(id TEXT)")
            raise RuntimeError("interrupted migration")

        with patch.dict(store.MIGRATIONS, {2: fail}):
            with self.assertRaises(RuntimeError):
                store.initialize()
        with opened(self.state / "state.sqlite3") as con:
            self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0], 0)
            self.assertIsNone(
                con.execute("SELECT name FROM sqlite_master WHERE name='must_rollback'").fetchone()
            )
            self.assertEqual(con.execute("SELECT count(*) FROM cases").fetchone()[0], 1)

    def test_newer_schema_is_refused(self):
        with opened(self.state / "state.sqlite3") as con:
            con.execute("PRAGMA user_version=999")
        with self.assertRaisesRegex(ValueError, "newer"):
            store.initialize()

    def test_discovery_work_migration_rolls_back_schema_and_preserves_runs(self):
        with patch.object(store, "SCHEMA_VERSION", 7):
            store.initialize()
        path = self.state / "state.sqlite3"
        with opened(path) as con:
            con.execute(
                "INSERT INTO operation_runs(id,catalog,mode,created_at) VALUES('saved','[]','updates','date')"
            )
            con.commit()
        migrate = store.MIGRATIONS[8]

        def fail(con):
            migrate(con)
            raise RuntimeError("migration interrupted")

        with (
            patch.dict(store.MIGRATIONS, {8: fail}),
            self.assertRaisesRegex(RuntimeError, "migration interrupted"),
        ):
            store.initialize()
        with opened(path) as con:
            self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0], 7)
            self.assertIsNone(
                con.execute("SELECT name FROM sqlite_master WHERE name='discovery_work'").fetchone()
            )
        backup = store.initialize()
        with opened(path) as con, opened(backup) as before:
            self.assertEqual(con.execute("SELECT id FROM operation_runs").fetchone()[0], "saved")
            self.assertEqual(before.execute("PRAGMA user_version").fetchone()[0], 7)

    def test_concurrent_initialization(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(lambda _: store.initialize(self.state), range(2)))
        with store.connection() as con:
            self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0], store.SCHEMA_VERSION)

    def test_read_does_not_reserve_writer_or_allow_writes(self):
        store.initialize()
        with store.connection() as reader:
            self.assertEqual(reader.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            reader.execute("SELECT * FROM cases").fetchall()
            with store.connection(write=True) as writer:
                writer.execute("INSERT INTO cases VALUES('case','job','label','date')")
            with self.assertRaises(sqlite3.OperationalError):
                reader.execute("INSERT INTO cases VALUES('other','job','label','date')")

    def test_save_proposal_rolls_back_context_and_receipts_on_failure(self):
        repository = store.SQLiteRepository(self.state)
        repository.initialize()
        payload = {"cases": [{"id": "case", "sources": ["message"]}]}
        with store.connection(write=True) as con:
            con.execute(
                "CREATE TRIGGER reject_context BEFORE INSERT ON proposal_context BEGIN SELECT RAISE(ABORT, 'failed'); END"
            )
        with self.assertRaises(sqlite3.IntegrityError):
            repository.save_proposal("proposal", "job", payload, "run", {}, "account")
        self.assertEqual(repository.load_proposals(["proposal"]), [None])

    def test_normal_reads_do_not_initialize_schema(self):
        store.initialize()
        with patch.object(
            store, "initialize", side_effect=AssertionError("unexpected schema work")
        ):
            with store.connection() as con:
                self.assertEqual(con.execute("SELECT count(*) FROM cases").fetchone()[0], 0)
