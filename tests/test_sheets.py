"""Contract tests against a stateful Sheets API double; no account or network used."""
import copy
import asyncio
import json
import tempfile
import unittest
import threading
import os
from datetime import datetime, timedelta, timezone
import urllib.request
from urllib.parse import urlencode
from pathlib import Path
from unittest.mock import MagicMock, patch

from google.auth.exceptions import RefreshError
from google.oauth2.credentials import Credentials
from googleapiclient.errors import HttpError
from httplib2 import Response
from jobtracker import config, proposals, sheets, sheets_auth, store, workbook


def cell(text, **extra):
    return {'userEnteredValue': {'stringValue': text}, **extra}


def document():
    header = ['Firma', 'Naslov oglasa ili rola', 'Direktan link', 'Status', 'Opis', 'Napomena']
    fmt = {'backgroundColor': {'red': 0.2}, 'textFormat': {'bold': True}}
    return {'spreadsheetId': 'test-document', 'properties': {'locale': 'sr_RS', 'timeZone': 'Europe/Belgrade'},
            'sheets': [{'properties': {'sheetId': 7, 'title': 'Oglasi', 'gridProperties': {
                'rowCount': 100, 'columnCount': 6, 'frozenRowCount': 1, 'frozenColumnCount': 1}},
                'conditionalFormats': [{'ranges': [{'sheetId': 7}], 'booleanRule': {'condition': {
                    'type': 'TEXT_EQ', 'values': [{'userEnteredValue': '4 Odbili me'}]}, 'format': fmt}}],
                'basicFilter': {'range': {'sheetId': 7, 'startRowIndex': 0, 'endColumnIndex': 6}},
                'data': [{'columnMetadata': [{'pixelSize': 180}] * 6, 'rowMetadata': [{'pixelSize': 28}],
                          'rowData': [{'values': [cell(t, userEnteredFormat=fmt) for t in header]},
                                      {'values': [cell('Acme'), cell('Engineer'), cell('https://example.test/1'),
                                        cell('3 Cekam', userEnteredFormat={'textFormat': {'italic': True}},
                                            dataValidation={'condition': {'type': 'ONE_OF_LIST', 'values': [
                                                {'userEnteredValue': '3 Cekam'}, {'userEnteredValue': '1 U toku'}]}}),
                                        {'userEnteredValue': {'formulaValue': '=1+1'}, 'effectiveValue': {'numberValue': 2}},
                                        cell('Keep this note')]}]}]}]}


class Request:
    def __init__(self, call):
        self.call = call

    def execute(self, num_retries=0):
        assert num_retries == 0
        return self.call()


class FakeSheets:
    def __init__(self):
        self.data = document()
        self.document_id = 'test-document'
        self.batches = []
        self.failure = None
        self.reads = []

    def spreadsheets(self):
        return self

    def get(self, **kwargs):
        assert kwargs['spreadsheetId'] == self.document_id
        self.reads.append(copy.deepcopy(kwargs))
        if kwargs.get('fields') == 'spreadsheetId,sheets(properties)':
            return Request(lambda: {'spreadsheetId':self.data['spreadsheetId'], 'sheets':[{'properties':copy.deepcopy(s['properties'])} for s in self.data['sheets']]})
        return Request(lambda: copy.deepcopy(self.data))

    def getByDataFilter(self, **kwargs):
        assert kwargs['spreadsheetId'] == self.document_id
        self.reads.append(copy.deepcopy(kwargs))
        def read():
            result = {'spreadsheetId': self.data['spreadsheetId'], 'sheets':[]}
            for source in self.data['sheets']:
                filters = [f['gridRange'] for f in kwargs['body']['dataFilters'] if f['gridRange']['sheetId'] == source['properties']['sheetId']]
                if not filters:
                    continue
                target = {k:copy.deepcopy(v) for k,v in source.items() if k != 'data'}
                target['data'] = []
                cells = sheets.cell_map(source)
                for grid in filters:
                    start, end = grid.get('startRowIndex',0), grid.get('endRowIndex', max([r+1 for r,c in cells] or [0]))
                    left, right = grid.get('startColumnIndex',0), grid.get('endColumnIndex',8)
                    block = {'startRow':start,'startColumn':left,'rowData':[]}
                    if 'columnMetadata' in kwargs['fields']:
                        block['columnMetadata'] = copy.deepcopy(source.get('data',[{}])[0].get('columnMetadata',[]))
                    for r in range(start,end):
                        values = []
                        for c in range(left,right):
                            value = copy.deepcopy(cells.get((r,c),{}))
                            if 'userEnteredFormat' not in kwargs['fields']:
                                value = {k:v for k,v in value.items() if k in ('userEnteredValue','effectiveValue','hyperlink')}
                            values.append(value)
                        block['rowData'].append({'values':values})
                    target['data'].append(block)
                result['sheets'].append(target)
            return result
        return Request(read)

    def batchUpdate(self, **kwargs):
        assert kwargs['spreadsheetId'] == self.document_id
        return Request(lambda: self.apply(kwargs['body']['requests']))

    def apply(self, requests):
        self.batches.append(copy.deepcopy(requests))
        if self.failure == 'before':
            raise OSError('offline')
        working = copy.deepcopy(self.data)
        by_id = {s['properties']['sheetId']: s for s in working['sheets']}
        for req in requests:
            if 'addSheet' in req:
                s = {'properties': copy.deepcopy(req['addSheet']['properties']), 'data': [{'rowData': []}]}
                working['sheets'].append(s)
                by_id[s['properties']['sheetId']] = s
            elif 'updateCells' in req:
                q = req['updateCells']
                assert q['fields'] in ('userEnteredValue', 'userEnteredFormat.textFormat.link')
                s = by_id[q['start']['sheetId']]
                rows = s['data'][0]['rowData']
                r, c = q['start']['rowIndex'], q['start']['columnIndex']
                while len(rows) <= r:
                    rows.append({'values': []})
                values = rows[r].setdefault('values', [])
                incoming = q['rows'][0]['values']
                while len(values) < c + len(incoming):
                    values.append({})
                for n, v in enumerate(incoming):
                    target = values[c+n]
                    if q['fields'] == 'userEnteredValue':
                        target['userEnteredValue'] = copy.deepcopy(v['userEnteredValue'])
                        target.pop('effectiveValue', None)
                        text = v['userEnteredValue'].get('stringValue', '')
                        link = {'uri': 'http://' + text} if text.endswith('.io') else None
                    else:
                        link = v.get('userEnteredFormat', {}).get('textFormat', {}).get('link')
                    if link:
                        target.setdefault('userEnteredFormat', {}).setdefault('textFormat', {})['link'] = copy.deepcopy(link)
                    else:
                        target.get('userEnteredFormat', {}).get('textFormat', {}).pop('link', None)
                        if target.get('userEnteredFormat', {}).get('textFormat') == {}:
                            target['userEnteredFormat'].pop('textFormat')
                        if target.get('userEnteredFormat') == {}:
                            target.pop('userEnteredFormat')
            elif 'appendDimension' in req:
                q = req['appendDimension']
                by_id[q['sheetId']]['properties']['gridProperties']['rowCount'] += q['length']
            elif 'repeatCell' in req:
                # Apply format to new sheets only; enough to test saved new-sheet styles.
                q = req['repeatCell']
                assert q['range']['sheetId'] != 7
            elif 'setBasicFilter' in req:
                q = req['setBasicFilter']['filter']
                by_id[q['range']['sheetId']]['basicFilter'] = q
            elif 'updateDimensionProperties' in req:
                q = req['updateDimensionProperties']
                assert q['range']['sheetId'] != 7
            else:
                raise AssertionError(req)
        self.data = working
        if self.failure == 'after':
            raise OSError('connection lost after commit')
        return {}


class SheetsWorkflow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.api = FakeSheets()
        patches = [patch.object(config, 'BACKEND', 'sheets'), patch.object(config, 'SPREADSHEET_ID', 'test-document'),
                   patch.object(config, 'STATE', root / 'state'), patch.object(config, 'AUTH', root / 'auth'),
                   patch.object(config, 'LOG', root / 'log'), patch.object(sheets, 'service', return_value=self.api)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)
        sheets.save_binding(sheets.discover_binding(self.api.data))
        self.job = workbook.refresh()[0][0]
        with store.connection() as con:
            con.execute('INSERT INTO cases VALUES(?,?,?,?)', ('case1', self.job['id'], 'First', store.now()))
            con.execute('INSERT INTO cases VALUES(?,?,?,?)', ('case2', self.job['id'], 'Second', store.now()))
            for cid, mid in [('case1', 'm1'), ('case2', 'm2')]:
                con.execute('INSERT INTO messages VALUES(?,?,?,?,?,?)',
                            (self.job['id'], mid, 'thread', 'approved', cid, '{}'))
        self.payload = {'job_status': '1 U toku', 'cases': [
            {'id': 'case1', 'status': '1 U toku', 'applied_date': '2026-11-01', 'sources': ['m1'],
             'stages': [{'number': 1, 'assigned_date': '2026-11-02', 'description': '=HYPERLINK("evil")', 'sources': ['m1']}]},
            {'id': 'case2', 'status': '3 Cekam', 'sources': ['m2']}]}

    def test_new_managed_sheets_copy_visual_styles_without_source_hyperlinks(self):
        source = self.api.data['sheets'][0]['data'][0]['rowData'][1]['values'][2]
        source['userEnteredFormat'] = {'textFormat': {
            'bold': True, 'link': {'uri': 'https://example.test/unrelated-job'}}}
        original = copy.deepcopy(source)
        plan = sheets.prepare(self.api.data, self.job, self.payload)
        styles = [item['repeatCell']['cell']['userEnteredFormat']
                  for item in plan['requests'] if 'repeatCell' in item]
        self.assertTrue(any(style.get('textFormat', {}).get('bold') for style in styles))
        self.assertTrue(all('link' not in style.get('textFormat', {}) for style in styles))
        self.assertEqual(source, original)

    def test_value_updates_preserve_existing_hyperlinks(self):
        target = self.api.data['sheets'][0]['data'][0]['rowData'][1]['values'][3]
        target['userEnteredFormat']['textFormat']['link'] = {'uri': 'https://example.test/keep'}
        before = copy.deepcopy(target['userEnteredFormat'])
        proposals.apply(proposals.create(self.job['id'], self.payload))
        self.assertEqual(sheets.cell_map(self.api.data['sheets'][0])[1, 3]['userEnteredFormat'], before)

    def test_domain_text_does_not_add_automatic_hyperlink_formatting(self):
        self.payload['cases'][0]['note'] = 'BlueGrid.io'
        proposals.apply(proposals.create(self.job['id'], self.payload))
        before = sheets.formatting(self.api.data)
        proposals.apply(proposals.create(self.job['id'], self.payload))
        self.assertEqual(sheets.formatting(self.api.data), before)
        history = workbook.application_history(self.job['id'])
        self.assertEqual(next(row for row in history if row['sheet'] == 'Prijave')['values']['Napomena'], 'BlueGrid.io')
        managed = next(sheet for sheet in self.api.data['sheets'] if sheet['properties']['title'] == 'Prijave')
        self.assertNotIn('link', sheets.cell_map(managed)[1, 7].get('userEnteredFormat', {}).get('textFormat', {}))

    def test_reads_fixed_sheet_id_even_after_rename(self):
        self.api.data['sheets'][0]['properties']['title'] = 'Renamed'
        self.assertEqual(workbook.rows()[0]['company'], 'Acme')
        self.assertEqual(workbook.refresh()[0][0]['id'], self.job['id'])
        self.assertEqual(self.api.batches, [])
        self.api.data['spreadsheetId'] = 'wrong'
        with self.assertRaisesRegex(ValueError, 'different document'):
            workbook.rows()

    def test_fixed_binding_and_picker_reject_other_files(self):
        sheets_auth.validate_selection(['test-document'])
        for picked in ([], ['wrong'], ['test-document', 'wrong']):
            with self.assertRaises(ValueError):
                sheets_auth.validate_selection(picked)
        with patch.object(config, 'SPREADSHEET_ID', 'other-document'):
            with self.assertRaisesRegex(ValueError, 'another document'):
                sheets.binding()

    def test_missing_setup_does_not_fallback_to_excel(self):
        sheets.binding_path().unlink()
        with self.assertRaisesRegex(ValueError, 'sheets-auth'):
            workbook.rows()

    def test_api_disabled_error_is_actionable_without_echoing_credentials(self):
        error = HttpError(Response({'status': '403'}), json.dumps({'error': {
            'message': 'sensitive-token-must-not-be-echoed',
            'details': [{'reason': 'SERVICE_DISABLED', 'metadata': {'service': 'drive.googleapis.com'}}]}}).encode())
        request = MagicMock()
        request.execute.side_effect = error
        with self.assertRaisesRegex(ValueError, 'SERVICE_DISABLED; drive.googleapis.com') as caught:
            sheets.execute(request)
        self.assertNotIn('sensitive-token', str(caught.exception))
        self.assertIn('Enable', str(caught.exception))

    def test_job_link_uses_hyperlink_target_instead_of_display_label(self):
        self.api.data['sheets'][0]['data'][0]['rowData'][1]['values'][2] = cell('Open job', hyperlink='https://example.test/real-ad')
        self.assertEqual(workbook.rows()[0]['url'], 'https://example.test/real-ad')

    def test_actual_google_headers_are_accepted_without_renaming_cells(self):
        values = self.api.data['sheets'][0]['data'][0]['rowData'][0]['values']
        values[1] = cell('Pozicija')
        values[2] = cell('Oglas')
        self.assertTrue(sheets.valid_headers(self.api.data['sheets'][0]))
        self.assertEqual(workbook.rows()[0]['title'], 'Engineer')

    def test_mcp_tools_keep_contract_and_trace_with_sheets_backend(self):
        import server
        async def exercise():
            listed = await server.mcp.call_tool('list_jobs', {'companies': ['Acme']})
            self.assertFalse(listed.isError)
            self.assertEqual(listed.structuredContent['jobs'][0]['id'], self.job['id'])
            self.assertIn('token_usage', listed.structuredContent['trace'])
            staged = await server.mcp.call_tool('propose_excel_changes', {
                'job_id': self.job['id'], 'proposal_json': json.dumps(self.payload)})
            self.assertFalse(staged.isError)
            self.assertEqual(staged.structuredContent['state'], 'ready_to_apply')
            self.assertEqual(self.api.batches, [])
            applied = await server.mcp.call_tool('apply_changes', {'proposal_ids':[staged.structuredContent['proposal_id']]})
            self.assertFalse(applied.isError)
            self.assertEqual(applied.structuredContent['results'][0]['state'],'applied')
            self.assertEqual(applied.structuredContent['trace']['metrics']['sheets_write_requests'],1)
            self.assertEqual(len(self.api.batches), 1)
        asyncio.run(exercise())

    def test_bad_headers_and_ambiguous_job_sheets(self):
        changed = copy.deepcopy(self.api.data)
        changed['sheets'][0]['data'][0]['rowData'][0]['values'][3] = cell('Wrong')
        with self.assertRaises(ValueError):
            sheets.validate_document(changed)
        self.api.data['sheets'].append(copy.deepcopy(self.api.data['sheets'][0]))
        with self.assertRaisesRegex(ValueError, 'exactly one'):
            sheets.discover_binding(self.api.data)

    def test_confirmation_one_batch_format_and_literal_formula(self):
        before = copy.deepcopy(self.api.data)
        pid = proposals.create(self.job['id'], self.payload)
        self.assertEqual(self.api.batches, [])
        backup = Path(proposals.apply(pid))
        self.assertTrue(backup.exists())
        self.assertEqual(len(self.api.batches), 1)
        self.assertEqual(sheets.formatting(before)[7], sheets.formatting(self.api.data)[7])
        main = sheets.cell_map(self.api.data['sheets'][0])
        self.assertEqual(main[1, 3]['userEnteredValue']['stringValue'], '1 U toku')
        self.assertEqual(main[1, 4]['userEnteredValue']['formulaValue'], '=1+1')
        history = workbook.application_history(self.job['id'])
        self.assertEqual(len(history), 3)
        stage = next(x for x in history if x['sheet'] == 'Faza 1')
        self.assertEqual(stage['values']['Opis'], '=HYPERLINK("evil")')
        self.assertEqual(proposals.apply(pid), str(backup))
        self.assertEqual(len(self.api.batches), 1)

    def test_updates_by_id_and_clears_omitted_stage_without_deleting_rows(self):
        proposals.apply(proposals.create(self.job['id'], self.payload))
        stage = next(s for s in self.api.data['sheets'] if s['properties']['title'] == 'Faza 1')
        stage['data'][0]['rowData'][1]['values'][5]['userEnteredFormat'] = {'textFormat': {'italic': True}}
        count = len(stage['data'][0]['rowData'])
        revised = copy.deepcopy(self.payload)
        revised['cases'][0]['stages'] = []
        revised['cases'][0]['status'] = '4 Odbili me'
        proposals.apply(proposals.create(self.job['id'], revised))
        stage = next(s for s in self.api.data['sheets'] if s['properties']['title'] == 'Faza 1')
        self.assertEqual(len(stage['data'][0]['rowData']), count)
        self.assertEqual(sheets.cell_map(stage)[1, 5]['userEnteredFormat'], {'textFormat': {'italic': True}})
        self.assertEqual(sheets.cell_map(stage)[1, 5]['userEnteredValue'], {})
        self.assertEqual(len(workbook.application_history(self.job['id'])), 2)
        self.assertFalse(any('deleteDimension' in r for batch in self.api.batches for r in batch))

    def test_stale_proposal_and_changed_row_never_write(self):
        pid = proposals.create(self.job['id'], self.payload)
        self.api.data['sheets'][0]['data'][0]['rowData'][1]['values'][0] = cell('Another company')
        with self.assertRaisesRegex(ValueError, 'changed'):
            proposals.apply(pid)
        self.assertEqual(self.api.batches, [])

    def test_formula_and_rich_text_targets_are_rejected_before_staging(self):
        for target in ({'userEnteredValue': {'formulaValue': '=1'}},
                       cell('3 Cekam', textFormatRuns=[{'startIndex': 0, 'format': {'bold': True}}])):
            self.api.data['sheets'][0]['data'][0]['rowData'][1]['values'][3] = target
            with self.assertRaisesRegex(ValueError, 'formula or rich text'):
                proposals.create(self.job['id'], self.payload)
        self.assertEqual(self.api.batches, [])

    def test_network_loss_after_commit_recovers_without_duplicate_batch(self):
        pid = proposals.create(self.job['id'], self.payload)
        self.api.failure = 'after'
        proposals.apply(pid)
        self.assertEqual(len(self.api.batches), 1)
        proposals.apply(pid)
        self.assertEqual(len(self.api.batches), 1)
        with store.connection() as con:
            self.assertEqual(con.execute('SELECT state FROM proposals WHERE id=?', (pid,)).fetchone()['state'], 'applied')

    def test_network_loss_before_commit_needs_explicit_second_confirmation(self):
        pid = proposals.create(self.job['id'], self.payload)
        self.api.failure = 'before'
        with self.assertRaisesRegex(ValueError, 'not confirmed'):
            proposals.apply(pid)
        self.assertEqual(len(self.api.batches), 1)
        self.api.failure = None
        proposals.apply(pid)
        self.assertEqual(len(self.api.batches), 2)
        self.assertEqual(len(workbook.application_history(self.job['id'])), 3)

    def test_crash_after_commit_before_db_ack_recovers(self):
        pid = proposals.create(self.job['id'], self.payload)
        with patch.object(sheets, 'finish', side_effect=OSError('process crash')):
            with self.assertRaises(OSError):
                proposals.apply(pid)
        proposals.apply(pid)
        self.assertEqual(len(self.api.batches), 1)

    def test_new_state_identity_not_excel_and_no_mail_migration(self):
        self.assertNotEqual(config.workspace_id('sheets', Path('x'), 'abc'), config.workspace_id('xlsx', Path('x'), 'abc'))
        self.assertEqual(config.workspace_id('sheets', Path('x'), 'abc'), config.workspace_id('sheets', Path('y'), 'abc'))
        with patch.object(config, 'STATE', Path(self.tmp.name) / 'another-state'):
            with store.connection() as con:
                self.assertEqual(con.execute('SELECT count(*) FROM messages').fetchone()[0], 0)

    def test_existing_history_cannot_be_silently_bound_to_another_source(self):
        sheets.binding_path().unlink()
        with self.assertRaisesRegex(ValueError, 'already contains job history'):
            sheets.save_binding({'spreadsheet_id': 'test-document', 'sheet_id': 7})

    def test_apply_audit_keeps_originating_tool_trace(self):
        token = store.TRACE_ID.set('originating-tool')
        try:
            pid = proposals.create(self.job['id'], self.payload)
        finally:
            store.TRACE_ID.reset(token)
        proposals.apply(pid)
        events = [json.loads(x) for x in (config.LOG / 'audit.jsonl').read_text().splitlines()]
        applied = next(x for x in events if x['event'] == 'proposal_applied')
        self.assertEqual(applied['trace_id'], 'originating-tool')
        self.assertIsNone(store.TRACE_ID.get())

    def test_unresolved_other_proposal_blocks_new_writes(self):
        first = proposals.create(self.job['id'], self.payload)
        second = proposals.create(self.job['id'], self.payload)
        with store.connection() as con:
            con.execute("UPDATE document_proposals SET outcome='uncertain' WHERE proposal_id=?", (first,))
        with self.assertRaisesRegex(ValueError, 'unresolved write'):
            proposals.apply(second)
        self.assertEqual(self.api.batches, [])

    def test_uncertain_write_can_be_closed_only_through_guarded_human_review(self):
        from jobtracker import ui
        pid = proposals.create(self.job['id'], self.payload)
        with store.connection() as con:
            con.execute("UPDATE document_proposals SET outcome='uncertain' WHERE proposal_id=?", (pid,))
        client = ui.app.test_client()
        headers = {'Host': '127.0.0.1:8765'}
        data = {'proposal_id': pid, 'job_id': self.job['id']}
        self.assertEqual(client.post('/resolve-sheets', headers=headers, data=data).status_code, 403)
        data['key'] = ui.key
        self.assertEqual(client.post('/resolve-sheets', headers=headers, data=data).status_code, 302)
        with store.connection() as con:
            state = con.execute('SELECT state FROM proposals WHERE id=?', (pid,)).fetchone()['state']
        self.assertEqual(state, 'reviewed_uncertain')
        self.assertEqual(self.api.batches, [])
        proposals.apply(proposals.create(self.job['id'], self.payload))
        self.assertEqual(len(self.api.batches), 1)

    def test_merged_target_is_rejected_before_staging(self):
        self.api.data['sheets'][0]['merges'] = [{'sheetId': 7, 'startRowIndex': 1, 'endRowIndex': 3,
                                               'startColumnIndex': 3, 'endColumnIndex': 4}]
        with self.assertRaisesRegex(ValueError, 'merged'):
            proposals.create(self.job['id'], self.payload)
        self.assertEqual(self.api.batches, [])

    def test_concurrent_format_change_is_reported_without_replaying_applied_values(self):
        pid = proposals.create(self.job['id'], self.payload)
        original_apply = self.api.apply
        def change_format(requests):
            result = original_apply(requests)
            self.api.data['sheets'][0]['data'][0]['rowData'][1]['values'][0]['userEnteredFormat'] = {'textFormat': {'bold': True}}
            return result
        with patch.object(self.api, 'apply', side_effect=change_format):
            with self.assertRaisesRegex(ValueError, 'presentation changed'):
                proposals.apply(pid)
        proposals.apply(pid)
        self.assertEqual(len(self.api.batches), 1)

    def test_desktop_picker_validates_selection_and_persists_separate_token(self):
        creds = Credentials(token='test-only', refresh_token='test-refresh', token_uri='https://oauth2.googleapis.com/token',
                            client_id='test-client', client_secret='test-secret', scopes=config.SHEETS_SCOPES)
        flow = MagicMock()
        flow.credentials = creds
        flow.authorization_url.return_value = ('https://accounts.google.com/test', 'test-state')
        drive = MagicMock()
        drive.files.return_value.get.return_value = Request(lambda: {
            'id': 'test-document', 'mimeType': 'application/vnd.google-apps.spreadsheet', 'capabilities': {'canEdit': True}})
        config.AUTH.mkdir(parents=True)
        secret_file = config.AUTH / 'credentials.json'
        secret_file.write_text('{}')
        gmail_token = config.AUTH / 'token.json'
        gmail_token.write_text('unchanged Gmail credential sentinel')
        callbacks = []

        def open_browser(url):
            query = urlencode({'state': 'test-state', 'code': 'test-code', 'picked_file_ids': 'test-document'})
            def respond():
                with urllib.request.urlopen(flow.redirect_uri + '?' + query, timeout=10) as response:
                    callbacks.append(response.status)
            thread = threading.Thread(target=respond)
            thread.start()
            self.addCleanup(thread.join, 10)

        with patch.object(sheets_auth.InstalledAppFlow, 'from_client_secrets_file', return_value=flow), \
             patch.dict(os.environ, {'GOOGLE_SHEETS_CLIENT_SECRET': str(secret_file)}), \
             patch.object(sheets_auth.webbrowser, 'open', side_effect=open_browser), \
             patch.object(sheets_auth, 'api', side_effect=lambda name, version, c: drive if name == 'drive' else self.api), \
             patch('builtins.print'):
            sheets_auth.authorize()
        self.assertEqual(callbacks, [200])
        self.assertTrue(sheets_auth.token_path().exists())
        self.assertEqual(gmail_token.read_text(), 'unchanged Gmail credential sentinel')
        kwargs = flow.authorization_url.call_args.kwargs
        self.assertEqual(kwargs['trigger_onepick'], 'true')
        self.assertEqual(kwargs['file_ids'], 'test-document')
        self.assertEqual(kwargs['include_granted_scopes'], 'false')
        flow.fetch_token.assert_called_once()
        self.assertEqual(self.api.batches, [])

    def test_revoked_auth_and_scope_isolation(self):
        config.AUTH.mkdir(parents=True)
        sheets_auth.token_path().write_text('{}')
        creds = MagicMock(scopes=config.SHEETS_SCOPES, expired=True, refresh_token='not-logged')
        creds.refresh.side_effect = RefreshError('revoked')
        with patch.object(sheets_auth.Credentials, 'from_authorized_user_file', return_value=creds):
            with self.assertRaisesRegex(ValueError, 'revoked'):
                sheets_auth.credentials()
            creds.scopes = ['https://www.googleapis.com/auth/drive']
            with self.assertRaisesRegex(ValueError, 'only drive.file'):
                sheets_auth.credentials()

    def test_failed_setup_reuses_approval_without_enabling_mcp_or_repeating_picker(self):
        creds = Credentials(token='test-only', refresh_token='test-refresh', token_uri='https://oauth2.googleapis.com/token',
                            client_id='test-client', client_secret='test-secret', scopes=config.SHEETS_SCOPES,
                            expiry=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1))
        sheets_auth.save_credentials(creds, sheets_auth.pending_path())
        drive = MagicMock()
        drive.files.return_value.get.return_value = Request(lambda: {
            'id': 'test-document', 'mimeType': 'application/vnd.google-apps.spreadsheet', 'capabilities': {'canEdit': True}})
        header = self.api.data['sheets'][0]['data'][0]['rowData'][0]['values'][2]
        original = copy.deepcopy(header)
        header['userEnteredValue']['stringValue'] = 'Unknown column'
        with patch.object(sheets_auth, 'api', side_effect=lambda name, version, c: drive if name == 'drive' else self.api), \
             patch.object(sheets_auth.webbrowser, 'open', side_effect=AssertionError('No further consent expected')), \
             patch('builtins.print'):
            with self.assertRaises(ValueError):
                sheets_auth.authorize()
            self.assertTrue(sheets_auth.pending_path().exists())
            self.assertFalse(sheets_auth.token_path().exists())
            with self.assertRaisesRegex(ValueError, 'authorization required'):
                sheets_auth.credentials()
            self.assertTrue((config.STATE / 'sheets-setup.json').exists())
            self.api.data['sheets'][0]['data'][0]['rowData'][0]['values'][2] = original
            sheets_auth.authorize()
        self.assertTrue(sheets_auth.token_path().exists())
        self.assertFalse(sheets_auth.pending_path().exists())

    def test_setup_keeps_pinned_sheet_after_rename_with_archived_candidates(self):
        creds = Credentials(token='test-only', refresh_token='test-refresh', token_uri='https://oauth2.googleapis.com/token',
                            client_id='test-client', client_secret='test-secret', scopes=config.SHEETS_SCOPES,
                            expiry=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1))
        sheets_auth.save_credentials(creds, sheets_auth.pending_path())
        archived = copy.deepcopy(self.api.data['sheets'][0])
        archived['properties'].update(sheetId=8, title='archive', hidden=True)
        self.api.data['sheets'].append(archived)
        self.api.data['sheets'][0]['properties']['title'] = 'renamed jobs'
        drive = MagicMock()
        drive.files.return_value.get.return_value = Request(lambda: {
            'id': 'test-document', 'mimeType': 'application/vnd.google-apps.spreadsheet', 'capabilities': {'canEdit': True}})
        with patch.object(sheets_auth, 'api', side_effect=lambda name, version, c: drive if name == 'drive' else self.api), \
             patch('builtins.print'):
            sheets_auth.authorize()
        self.assertEqual(sheets.binding()['sheet_id'], 7)

    def test_live_verifier_writes_only_its_copy_and_keeps_source_binding(self):
        from jobtracker import sheets_verify
        original_state = config.STATE
        original = copy.deepcopy(self.api.data)
        copied_api = FakeSheets()
        copied_api.document_id = 'test-copy'
        copied_api.data = copy.deepcopy(original)
        copied_api.data['spreadsheetId'] = 'test-copy'
        drive = MagicMock()
        drive.files.return_value.copy.return_value = Request(lambda: {'id': 'test-copy'})
        with patch.object(sheets_auth, 'api', return_value=drive), \
             patch.object(sheets, 'service', side_effect=lambda: copied_api if config.SPREADSHEET_ID == 'test-copy' else self.api), \
             patch('builtins.print'):
            sheets_verify.run()
        self.assertEqual(config.SPREADSHEET_ID, 'test-document')
        self.assertEqual(config.STATE, original_state)
        self.assertEqual(self.api.batches, [])
        self.assertEqual(self.api.data, original)
        self.assertEqual(len(copied_api.batches), 2)
        report = json.loads((config.LOG / 'sheets-verification' / 'test-copy' / 'report.json').read_text())
        self.assertTrue(report['passed'])
        self.assertTrue(report['source_unchanged'])


if __name__ == '__main__':
    unittest.main()
