import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from openpyxl import Workbook
from jobtracker import config, sheets
from scripts import import_excel_jobs as importer
from test_sheets import document, cell


class ExcelImport(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        for p in (patch.object(config, 'STATE', root/'state'), patch.object(config,'SPREADSHEET_ID','test-document')):
            p.start()
            self.addCleanup(p.stop)
        self.data = document()
        main = self.data['sheets'][0]
        main['properties']['gridProperties'].update(rowCount=2,columnCount=10)
        header = main['data'][0]['rowData'][0]['values']
        header.extend([cell(x) for x in ['Faza','Napomene i dodatne info','pitati','copy oglasa']])
        main['tables']=[{'tableId':'table','range':{'sheetId':7,'startRowIndex':0,'endRowIndex':2,
            'startColumnIndex':0,'endColumnIndex':10},'columnProperties':[{'columnIndex':3,
            'dataValidationRule':{'condition':{'type':'ONE_OF_LIST','values':[{'userEnteredValue':'3 Cekam'}]}}}]}]
        sheets.save_binding({'spreadsheet_id':'test-document','sheet_id':7})
        self.path = root/'source.xlsx'
        book = Workbook()
        ws=book.active
        ws.append(['Firma','Naslov oglasa ili rola','Direktan link','Status','Opis oglasa','Napomena'])
        ws.append(['Acme','Engineer','https://example.test/1','Changed','Existing description','Existing note'])
        for _ in range(2):
            ws.append(['Acme','Engineer','https://example.test/2','3 Cekam','Description','+literal note'])
        book.save(self.path)
        book.close()

    def test_skips_existing_and_duplicate_rows_but_keeps_distinct_ad_links(self):
        records=importer.additions(self.path,self.data)
        self.assertEqual(len(records),1)
        self.assertEqual(records[0][2],'https://example.test/2')
        self.assertEqual(records[0][7],'+literal note')
        self.assertEqual(records[0][9],'Description')
        self.assertEqual(records[0][4:7],['','',''])

    def test_requests_append_only_and_extend_native_table_without_empty_validation(self):
        records=importer.additions(self.path,self.data)
        requests,start=importer.requests_for(self.data,records)
        self.assertEqual(start,2)
        update=next(r['updateCells'] for r in requests if 'updateCells' in r)
        self.assertEqual(update['start'],{'sheetId':7,'rowIndex':2,'columnIndex':0})
        self.assertNotIn('dataValidation',update['fields'])
        self.assertEqual(update['rows'][0]['values'][7]['userEnteredValue'],{'stringValue':'+literal note'})
        table=next(r['updateTable'] for r in requests if 'updateTable' in r)
        self.assertEqual(table['table']['range']['endRowIndex'],3)
        records[0][3]='Unknown status'
        with self.assertRaisesRegex(ValueError,'outside the existing dropdown'):
            importer.requests_for(self.data,records)

    def test_preservation_check_detects_existing_cell_edits(self):
        after=copy.deepcopy(self.data)
        after['sheets'][0]['data'][0]['rowData'][1]['values'][0]=cell('Overwritten')
        with self.assertRaisesRegex(ValueError,'Existing cell changed'):
            importer.verify(self.data,after,[],2)


if __name__=='__main__':
    unittest.main()
