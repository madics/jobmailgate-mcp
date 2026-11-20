"""Append missing local XLSX jobs to the fixed, authorized Sheets document."""
import argparse
import copy
import json
from pathlib import Path
from openpyxl import load_workbook
from jobtracker import config, sheets, sheets_auth, store, workbook


def key(company, title, url):
    return tuple(workbook.norm(str(v or '')) for v in (company, title, url))


def additions(path, data):
    main = sheets.main_sheet(data)
    existing = {key(r['company'], r['title'], r['url']) for r in sheets.rows(data)}
    result = []
    book = load_workbook(path, read_only=True, data_only=True)
    try:
        records = book.worksheets[0].iter_rows(values_only=True)
        header = list(next(records))
        if header[:6] != ['Firma', 'Naslov oglasa ili rola', 'Direktan link', 'Status', 'Opis oglasa', 'Napomena']:
            raise ValueError('Unexpected local workbook headers.')
        remote_header = sheets.sheet_rows(main, 10)[0]
        if remote_header[7] != 'Napomene i dodatne info' or remote_header[9] != 'copy oglasa':
            raise ValueError('Unexpected destination description/note columns.')
        for row in records:
            values = (list(row) + [''] * 6)[:6]
            company, title, url, status, description, note = [str(v or '') for v in values]
            identity = key(company, title, url)
            if not company or not title or identity in existing:
                continue
            record = [company, title, url, status, '', '', '', note, '', description]
            if any(len(v) > 50000 for v in record):
                raise ValueError('A source cell exceeds the Sheets cell text limit; refusing truncation.')
            result.append(record)
            existing.add(identity)
    finally:
        book.close()
    return result


def requests_for(data, records):
    main = sheets.main_sheet(data)
    sid = main['properties']['sheetId']
    cells = sheets.cell_map(main)
    start = max((r+1 for (r, c), v in cells.items() if v.get('userEnteredValue')), default=1)
    end = start + len(records)
    requests = []
    if end > main['properties']['gridProperties']['rowCount']:
        requests.append({'appendDimension': {'sheetId': sid, 'dimension': 'ROWS',
            'length': end-main['properties']['gridProperties']['rowCount']}})
    tables = main.get('tables', [])
    if len(tables) != 1 or tables[0]['range'].get('endRowIndex') != start:
        raise ValueError('Expected one native table ending at the append boundary.')
    table = tables[0]
    allowed = next((c.get('dataValidationRule', {}).get('condition', {}).get('values', [])
                    for c in table.get('columnProperties', []) if c.get('columnIndex') == 3), [])
    if allowed and any(r[3] and r[3] not in {v['userEnteredValue'] for v in allowed} for r in records):
        raise ValueError('A source status is outside the existing dropdown choices.')
    table_range = dict(table['range'], endRowIndex=end)
    requests.append({'updateTable': {'table': {'tableId': table['tableId'], 'range': table_range}, 'fields': 'range'}})
    rows = []
    for record in records:
        row = []
        for col, value in enumerate(record):
            template = cells.get((start-1, col), {})
            fmt = copy.deepcopy(template.get('userEnteredFormat', {}))
            fmt.get('textFormat', {}).pop('link', None)
            row.append({'userEnteredValue': sheets.entered(value), 'userEnteredFormat': fmt})
        rows.append({'values': row})
    requests.append({'updateCells': {'start': {'sheetId': sid, 'rowIndex': start, 'columnIndex': 0},
        'rows': rows, 'fields': 'userEnteredValue,userEnteredFormat'}})
    for i, rule in enumerate(main.get('conditionalFormats', [])):
        updated = copy.deepcopy(rule)
        changed = False
        for area in updated.get('ranges', []):
            if area.get('endRowIndex') == start:
                area['endRowIndex'] = end
                changed = True
        if changed:
            requests.append({'updateConditionalFormatRule': {'index': i, 'sheetId': sid, 'rule': updated}})
    return requests, start


def verify(before, after, records, start):
    old_main, new_main = sheets.main_sheet(before), sheets.main_sheet(after)
    old_cells, new_cells = sheets.cell_map(old_main), sheets.cell_map(new_main)
    for pos, cell in old_cells.items():
        for field in ('userEnteredValue', 'userEnteredFormat', 'dataValidation', 'note', 'textFormatRuns', 'chipRuns'):
            if cell.get(field) != new_cells.get(pos, {}).get(field):
                raise ValueError(f'Existing cell changed at row {pos[0]+1}, column {pos[1]+1}, field {field}.')
    for r, record in enumerate(records, start):
        for c, value in enumerate(record):
            if sheets.value(new_cells.get((r,c), {})) != value:
                raise ValueError(f'Imported value mismatch at row {r+1}, column {c+1}.')
    old_ids = {s['properties']['sheetId']:s for s in before['sheets'] if s['properties']['sheetId'] != old_main['properties']['sheetId']}
    for s in after['sheets']:
        sid = s['properties']['sheetId']
        if sid in old_ids and s != old_ids[sid]:
            raise ValueError('An unrelated sheet changed during import.')
    if old_main['data'][0].get('columnMetadata') != new_main['data'][0].get('columnMetadata'):
        raise ValueError('Column dimensions changed.')
    end = start + len(records)
    if new_main['tables'][0]['range']['endRowIndex'] != end:
        raise ValueError('Native table was not extended.')
    if len(sheets.rows(after)) != len(sheets.rows(before)) + len(records):
        raise ValueError('Job count mismatch.')
    return {'added': len(records), 'total_jobs': len(sheets.rows(after)), 'first_row': start+1,
            'last_row': end, 'existing_cells_preserved': True, 'other_sheets_preserved': True}


def import_jobs(path):
    with sheets.write_lock():
        before = sheets.snapshot()
        records = additions(path, before)
        if not records:
            return {'added': 0, 'total_jobs': len(sheets.rows(before))}
        requests, start = requests_for(before, records)
        directory = config.STATE / 'excel-import'
        directory.mkdir(parents=True, exist_ok=True)
        (directory/'before.json').write_text(json.dumps(before,ensure_ascii=False),encoding='utf-8')
        (directory/'request.json').write_text(json.dumps(requests,ensure_ascii=False),encoding='utf-8')
        if sheets.digest(sheets.snapshot()) != sheets.digest(before):
            raise ValueError('Document changed during preparation; retry against current contents.')
        try:
            sheets.execute(sheets.service().spreadsheets().batchUpdate(spreadsheetId=config.SPREADSHEET_ID,body={'requests':requests}))
        except Exception:
            after = sheets.snapshot()
            verify(before,after,records,start)  # acknowledge only a fully committed batch
        else:
            after = sheets.snapshot()
        report = verify(before,after,records,start)
        (directory/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        store.audit('excel_jobs_imported',document_id=config.SPREADSHEET_ID,source=str(path),**report)
        return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,default=config.ROOT/'1- Job search.xlsx')
    parser.add_argument('--test-copy',action='store_true')
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args()
    if not args.test_copy and not args.apply:
        print(json.dumps({'missing':len(additions(args.source,sheets.snapshot()))}))
        return
    source_id,source_state=config.SPREADSHEET_ID,config.STATE
    try:
        if args.test_copy:
            original=sheets.binding()
            drive=sheets_auth.api('drive','v3')
            new=sheets.execute(drive.files().copy(fileId=source_id,supportsAllDrives=True,
                body={'name':'Job Application Tracker Excel import verification '+store.now()},fields='id'))
            if new['id']==source_id:
                raise ValueError('Copy returned source identity.')
            config.SPREADSHEET_ID=new['id']
            config.STATE=config.LOG/'excel-import-test'/new['id']
            data=sheets.fetch()
            # Native Drive copy preserves sheet IDs; verify before pinning.
            bound=dict(original,spreadsheet_id=new['id'])
            sheets.validate_document(data,bound)
            sheets.save_binding(bound)
            print('Verification copy: https://docs.google.com/spreadsheets/d/'+new['id']+'/edit',flush=True)
        print(json.dumps(import_jobs(args.source)),flush=True)
    finally:
        config.SPREADSHEET_ID,config.STATE=source_id,source_state


if __name__=='__main__':
    main()
