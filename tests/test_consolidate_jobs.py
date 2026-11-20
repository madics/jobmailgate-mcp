import copy
import unittest
from unittest.mock import patch
from scripts import consolidate_jobs as migration
from jobtracker import sheets


class Consolidation(unittest.TestCase):
    def setUp(self):
        def source(sid):
            return {'properties': {'sheetId': sid, 'title': f'batch {sid}', 'gridProperties': {'rowCount': 2, 'columnCount': 4}},
                    'data': [{'rowData': [{'values': [{'userEnteredValue': {'stringValue': v}} for v in
                        ['Firma', 'Pozicija', 'Oglas', 'Status']]}, {'values': [
                        {'userEnteredValue': {'stringValue': v}} for v in ['Acme', 'Engineer', 'https://job', 'Pending']]}]}]}
        self.before = {'sheets': [source(migration.PRIMARY), source(migration.SECONDARY)]}

    def after(self):
        data = copy.deepcopy(self.before)
        jobs = copy.deepcopy(data['sheets'][0])
        jobs['properties'].update(sheetId=123, title='jobs')
        data['sheets'].append(jobs)
        for s in data['sheets'][:2]:
            s['properties']['hidden'] = True
        return data

    def test_identical_batches_become_one_set_with_archives_and_jobs_binding(self):
        self.assertEqual(migration.analyze(self.before)[2], 1)
        after = self.after()
        self.assertTrue(migration.verify(self.before, after)['passed'])
        with patch.object(sheets.config, 'SPREADSHEET_ID', 'doc'):
            self.assertEqual(sheets.discover_binding(after)['sheet_id'], 123)

    def test_different_status_or_cv_link_blocks_silent_deduplication(self):
        second = self.before['sheets'][1]['data'][0]['rowData'][1]['values']
        second[3]['userEnteredValue']['stringValue'] = 'Rejected'
        with self.assertRaisesRegex(ValueError, 'not semantically identical'):
            migration.analyze(self.before)
        second[3]['userEnteredValue']['stringValue'] = 'Pending'
        second[0]['chipRuns'] = [{'chip': {'richLinkProperties': {'uri': 'https://different-cv'}}}]
        with self.assertRaises(ValueError):
            migration.analyze(self.before)

    def test_empty_trailing_chip_run_is_equivalent_and_format_is_preserved(self):
        chip = {'chip': {'richLinkProperties': {'uri': 'https://cv'}}}
        for s in self.before['sheets']:
            s['data'][0]['rowData'][1]['values'][0]['chipRuns'] = [copy.deepcopy(chip)]
        self.before['sheets'][1]['data'][0]['rowData'][1]['values'][0]['chipRuns'].append({'startIndex': 1})
        self.assertEqual(migration.analyze(self.before)[2], 1)
        after = self.after()
        after['sheets'][-1]['data'][0]['rowData'][1]['values'][0]['userEnteredFormat'] = {'textFormat': {'bold': True}}
        with self.assertRaisesRegex(ValueError, 'does not preserve'):
            migration.verify(self.before, after)

    def test_portal_mutation_or_lost_dropdown_option_is_rejected(self):
        self.before['sheets'][0]['tables'] = [{'columnProperties': [{'columnIndex': 3,
            'dataValidationRule': {'condition': {'values': [{'userEnteredValue': 'Pending'}]}}}]}]
        self.before['sheets'][1]['tables'] = [{'columnProperties': [{'columnIndex': 3,
            'dataValidationRule': {'condition': {'values': [{'userEnteredValue': 'Rejected'}]}}}]}]
        with self.assertRaisesRegex(ValueError, 'dropdown options'):
            migration.analyze(self.before)

    def test_new_banding_object_ids_do_not_count_as_style_changes(self):
        self.before['sheets'][0]['bandedRanges'] = [{'bandedRangeId': 10, 'bandedRangeReference': 'old',
            'range': {'sheetId': migration.PRIMARY}, 'rowProperties': {'firstBandColor': {'red': 1}}}]
        after = self.after()
        band = after['sheets'][-1]['bandedRanges'][0]
        band.update(bandedRangeId=11, bandedRangeReference='new')
        band['range']['sheetId'] = 123
        self.assertTrue(migration.verify(self.before, after)['passed'])

    def test_portal_content_is_preserved(self):
        portal = copy.deepcopy(self.before['sheets'][0])
        portal['properties'].update(sheetId=99, title='portali za poslove')
        self.before['sheets'].append(portal)
        after = self.after()
        # after() archives the first two source tabs only.
        after['sheets'][2]['data'][0]['rowData'][1]['values'][0]['userEnteredValue']['stringValue'] = 'Modified'
        with self.assertRaisesRegex(ValueError, 'original sheet changed'):
            migration.verify(self.before, after)


if __name__ == '__main__':
    unittest.main()
