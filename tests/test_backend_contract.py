import unittest

from helpers.gmail import AgentFixture
from helpers.sheets import SheetsFixture

from jobmailgate import batch, workbook
from jobmailgate.adapters.backends import backend


class BackendContract:
    def test_backend_contract_status_write_and_recovery(self):
        table = backend()
        self.assertGreater(len(table.read_catalog()), 0)
        job = workbook.refresh()[0][0]
        payload = {"job_status": "4 Odbili me", "cases": []}
        self.assertIsInstance(table.prepare(job, payload), dict)
        pid = batch.create(job["id"], payload)
        self.assertEqual(table.apply([pid])[0]["state"], "applied")
        self.assertEqual(workbook.job(job["id"])["status"], "4 Odbili me")
        self.assertIsInstance(table.read_history(job["id"]), list)
        table.recover()
        self.assertEqual(table.apply([pid])[0]["state"], "applied")


class SheetsContract(SheetsFixture, BackendContract, unittest.TestCase):
    pass


class ExcelContract(AgentFixture, BackendContract, unittest.TestCase):
    pass
