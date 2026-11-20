import base64
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from openpyxl import Workbook
from jobtracker import agent_flow, config, gmail, proposals, store, workbook, ui


class FakeRequest:
    def __init__(self, data): self.data = data
    def execute(self): return self.data


class FakeUsers:
    def __init__(self): self.calls = []
    def users(self): return self
    def messages(self): return self
    def threads(self): return self
    def list(self, **kwargs):
        self.calls.append(('list', kwargs))
        return FakeRequest({'messages':[{'id':'m1'}]})
    def get(self, **kwargs):
        self.calls.append(('get', kwargs))
        raw = {'id':'m1', 'threadId':'t1', 'internalDate':'1700000000000', 'labelIds':['INBOX'],
               'snippet':'SHOULD_NOT_BE_IN_HEADERS', 'payload':{'headers':[{'name':'From','value':'jobs@acme.com'},
                   {'name':'Subject','value':'Software Engineer'}]}}
        if kwargs.get('format') == 'full':
            raw['payload'].update({'mimeType':'text/plain','body':{'data':base64.urlsafe_b64encode(b'Full application message').decode()}})
        return FakeRequest(raw)


class AgentFlow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        book = root / 'jobs.xlsx'
        wb = Workbook()
        wb.active.append(['Firma', 'Naslov oglasa ili rola', 'Direktan link', 'Status'])
        wb.active.append(['Acme', 'Software Engineer', 'https://example.com/jobs/1234567890', '3 Cekam'])
        wb.active.append(['Acme', 'Platform Engineer', 'https://example.com/jobs/2234567890', '3 Cekam'])
        wb.save(book)
        self.patches = [patch.object(config, 'BACKEND', 'xlsx'), patch.object(config, 'WORKBOOK', book), patch.object(config, 'STATE', root/'state'),
                        patch.object(config, 'LOG', root/'log'), patch.object(config, 'START_DATE', '')]
        for p in self.patches: p.start()
        self.jobs = workbook.refresh()[0]
        self.api = FakeUsers()
        self.service = patch.object(gmail, 'service', return_value=self.api)
        self.service.start()

    def tearDown(self):
        self.service.stop()
        for p in reversed(self.patches): p.stop()
        self.tmp.cleanup()

    def test_header_first_full_message_and_agent_assignment(self):
        job_id = self.jobs[0]['id']
        result = agent_flow.search(job_id)
        self.assertEqual(result['total'], 1)
        self.assertNotIn('SHOULD_NOT_BE_IN_HEADERS', json.dumps(result))
        self.assertNotIn('Full application message', json.dumps(result))
        self.assertTrue(all(kwargs['format'] == 'metadata' for kind, kwargs in self.api.calls if kind == 'get'))
        with self.assertRaises(ValueError): agent_flow.read_candidates(job_id, ['unrelated'])
        message = agent_flow.read_candidates(job_id, ['m1'])['messages'][0]
        self.assertEqual(message['bodies'][0]['text'], 'Full application message')
        self.assertEqual(agent_flow.list_headers(job_id, only_unread=True)['total'], 0)
        assignment = agent_flow.assign(job_id, ['m1'], label='Prijava 2023')
        self.assertTrue(assignment['case_id'])
        self.assertEqual(agent_flow.list_headers(job_id)['candidates'][0]['assigned_case_id'], assignment['case_id'])
        payload = {'cases':[{'id':assignment['case_id'], 'sources':['m1'], 'status':'3 Cekam', 'stages':[]}]}
        self.assertTrue(proposals.create(job_id, payload))
        self.assertEqual(gmail.approved(job_id, new_only=True), [])

    def test_agent_can_move_a_read_candidate_to_another_workbook_role(self):
        source = self.jobs[0]['id']
        target = self.jobs[1]['id']
        agent_flow.search(source)
        agent_flow.read_candidates(source, ['m1'])
        result = agent_flow.assign(target, ['m1'], label='Platform application', source_job_id=source)
        self.assertEqual(result['job_id'], target)
        self.assertEqual(agent_flow.list_headers(target, only_unread=True)['total'], 0)
        proposals.create(target, {'cases':[{'id':result['case_id'], 'sources':['m1'], 'stages':[]}]})
        with store.connection() as con:
            self.assertEqual(con.execute('SELECT source_job_id FROM agent_assignments WHERE job_id=?', (target,)).fetchone()['source_job_id'], source)

    def test_manual_rejection_is_not_overridden(self):
        job_id = self.jobs[0]['id']
        agent_flow.search(job_id)
        agent_flow.read_candidates(job_id, ['m1'])
        with store.connection() as con:
            con.execute('INSERT INTO messages VALUES(?,?,?,?,?,?)', (job_id, 'm1', 't1', 'rejected', None, '{}'))
        with self.assertRaises(ValueError): agent_flow.read_candidates(job_id, ['m1'])
        with self.assertRaises(ValueError): agent_flow.assign(job_id, ['m1'], label='New')
        self.assertEqual(agent_flow.list_headers(job_id)['total'], 0)

    def test_case_reassignment_needs_explicit_flag(self):
        job_id = self.jobs[0]['id']
        agent_flow.search(job_id)
        agent_flow.read_candidates(job_id, ['m1'])
        first = agent_flow.assign(job_id, ['m1'], label='First')
        with self.assertRaises(ValueError): agent_flow.assign(job_id, ['m1'], label='Second')
        second = agent_flow.assign(job_id, ['m1'], label='Second', reassign=True)
        self.assertNotEqual(first['case_id'], second['case_id'])

    def test_later_manual_rejection_revokes_agent_assignment(self):
        job_id = self.jobs[0]['id']
        agent_flow.search(job_id)
        agent_flow.read_candidates(job_id, ['m1'])
        assignment = agent_flow.assign(job_id, ['m1'], label='First')
        with store.connection() as con:
            con.execute('INSERT INTO messages VALUES(?,?,?,?,?,?)', (job_id, 'm1', 't1', 'pending', None, '{}'))
        response = ui.app.test_client().post('/review', headers={'Host':f'127.0.0.1:{ui.port}'}, data={'key':ui.key, 'job_id':job_id, 'action_m1':'reject'})
        self.assertEqual(response.status_code, 302)
        with store.connection() as con:
            self.assertIsNone(con.execute('SELECT 1 FROM agent_assignments WHERE job_id=? AND message_id=?', (job_id, 'm1')).fetchone())
        self.assertEqual(gmail.approved(job_id), [])
        with self.assertRaises(ValueError):
            proposals.create(job_id, {'cases':[{'id':assignment['case_id'], 'sources':['m1'], 'stages':[]}]})

    def test_rejected_legacy_message_masks_stale_agent_assignment(self):
        job_id = self.jobs[0]['id']
        agent_flow.search(job_id)
        agent_flow.read_candidates(job_id, ['m1'])
        assignment = agent_flow.assign(job_id, ['m1'], label='First')
        with store.connection() as con:
            con.execute('INSERT INTO messages VALUES(?,?,?,?,?,?)', (job_id, 'm1', 't1', 'rejected', None, '{}'))
        self.assertEqual(gmail.approved(job_id), [])
        with self.assertRaises(ValueError):
            proposals.create(job_id, {'cases':[{'id':assignment['case_id'], 'sources':['m1'], 'stages':[]}]})


if __name__ == '__main__': unittest.main()
