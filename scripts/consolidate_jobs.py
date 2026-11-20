"""Explicit one-off migration for the approved two batches; never an MCP tool.

Only identical job records are consolidated. Native duplication preserves the
selected batch's table, smart chips and presentation. Original tabs are archived.
"""
import argparse
import copy
import json
from google.oauth2.credentials import Credentials
from jobtracker import config, sheets, sheets_auth, store

PRIMARY = 1161698173
SECONDARY = 0


def approval():
    if sheets_auth.pending_path().exists():
        return Credentials.from_authorized_user_file(str(sheets_auth.pending_path()))
    return sheets_auth.credentials()


def content(sheet):
    result = {}
    for pos, c in sheets.cell_map(sheet).items():
        record = {k: c[k] for k in ('userEnteredValue', 'note', 'textFormatRuns') if c.get(k)}
        chips = [{'startIndex': r.get('startIndex', 0), 'chip': r['chip']}
                 for r in c.get('chipRuns', []) if r.get('chip')]
        if chips:
            record['chipRuns'] = chips
        if record:
            result[str(pos)] = record
    return result


def normalized(sheet):
    out = copy.deepcopy(sheet)
    sid = out['properties']['sheetId']
    for k in ('sheetId', 'title', 'index', 'hidden'):
        out['properties'].pop(k, None)
    for table in out.get('tables', []):
        for k in ('tableId', 'name'):
            table.pop(k, None)
    for band in out.get('bandedRanges', []):
        # Native duplication allocates new object identities, without changing colors/ranges.
        for k in ('bandedRangeId', 'bandedRangeReference'):
            band.pop(k, None)
    for block in out.get('data', []):
        for row in block.get('rowData', []):
            for cell in row.get('values', []):
                for k in ('effectiveValue', 'formattedValue', 'hyperlink'):
                    cell.pop(k, None)
                if 'chipRuns' in cell:
                    cell['chipRuns'] = [{'startIndex': r.get('startIndex', 0), 'chip': r['chip']}
                                        for r in cell['chipRuns'] if r.get('chip')]

    def remap(value):
        if isinstance(value, list):
            return [remap(x) for x in value]
        if isinstance(value, dict):
            return {k: ('SELF' if k == 'sheetId' and v == sid else remap(v)) for k, v in value.items()}
        return value
    return remap(out)


def analyze(data):
    by_id = {s['properties']['sheetId']: s for s in data['sheets']}
    if PRIMARY not in by_id or SECONDARY not in by_id:
        raise ValueError('The two approved source batches are missing.')
    a, b = by_id[PRIMARY], by_id[SECONDARY]
    if not sheets.valid_headers(a) or not sheets.valid_headers(b) or content(a) != content(b):
        raise ValueError('Batches are not semantically identical. Refusing automatic deduplication.')
    # Never discard a dropdown option that exists only in the archived batch.
    def dropdowns(s):
        return {c.get('columnIndex', 0): {v.get('userEnteredValue', '') for v in
            c.get('dataValidationRule', {}).get('condition', {}).get('values', [])}
            for t in s.get('tables', []) for c in t.get('columnProperties', [])}
    first, second = dropdowns(a), dropdowns(b)
    if any(not values <= first.get(col, set()) for col, values in second.items()):
        raise ValueError('The selected style source lacks dropdown options from the other batch.')
    jobs = sum(bool(r[0] and r[1]) for r in sheets.sheet_rows(a, 4)[1:])
    return a, b, jobs


def verify(before, after):
    source, _, count = analyze(before)
    found = [s for s in after['sheets'] if s['properties']['title'] == 'jobs']
    if len(found) != 1 or normalized(found[0]) != normalized(source):
        raise ValueError('Consolidated jobs sheet does not preserve source content and presentation.')
    after_ids = {s['properties']['sheetId']: s for s in after['sheets']}
    for old in before['sheets']:
        actual = after_ids.get(old['properties']['sheetId'])
        if not actual or normalized(actual) != normalized(old) or actual['properties']['title'] != old['properties']['title']:
            raise ValueError('An original sheet changed beyond archival visibility/order.')
        if old['properties']['sheetId'] in (PRIMARY, SECONDARY) and not actual['properties'].get('hidden'):
            raise ValueError('An original batch was not archived.')
    return {'passed': True, 'unique_jobs': count, 'sheet_id': found[0]['properties']['sheetId'],
            'source_format_preserved': True, 'originals_preserved': True, 'smart_chips_preserved': True}


def migrate(client):
    before = sheets.fetch(client)
    analyze(before)
    existing = [s for s in before['sheets'] if s['properties']['title'] == 'jobs']
    if existing:
        # Handles a lost acknowledgement after a successful atomic migration.
        originals = copy.deepcopy(before)
        originals['sheets'] = [s for s in originals['sheets'] if s['properties']['title'] != 'jobs']
        return verify(originals, before)
    new_id = max(s['properties']['sheetId'] for s in before['sheets']) + 1
    requests = [{'duplicateSheet': {'sourceSheetId': PRIMARY, 'newSheetId': new_id,
                                  'newSheetName': 'jobs', 'insertSheetIndex': 0}}]
    requests.extend({'updateSheetProperties': {'properties': {'sheetId': sid, 'hidden': True}, 'fields': 'hidden'}}
                    for sid in (PRIMARY, SECONDARY))
    directory = config.STATE / 'consolidation'
    directory.mkdir(parents=True, exist_ok=True)
    (directory / 'before.json').write_text(json.dumps(before, ensure_ascii=False), encoding='utf-8')
    (directory / 'request.json').write_text(json.dumps(requests), encoding='utf-8')
    try:
        sheets.execute(client.spreadsheets().batchUpdate(spreadsheetId=config.SPREADSHEET_ID,
                                                        body={'requests': requests}))
    except Exception:
        after = sheets.fetch(client)
        if not any(s['properties']['title'] == 'jobs' for s in after['sheets']):
            raise
    else:
        after = sheets.fetch(client)
    report = verify(before, after)
    (directory / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    store.audit('job_sheets_consolidated', document_id=config.SPREADSHEET_ID, **report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--test-copy', action='store_true')
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    creds = approval()
    client = sheets_auth.api('sheets', 'v4', creds)
    if not args.test_copy and not args.apply:
        print(json.dumps({'unique_jobs': analyze(sheets.fetch(client))[2], 'changes_made': False}))
        return
    original_id, original_state = config.SPREADSHEET_ID, config.STATE
    try:
        if args.test_copy:
            drive = sheets_auth.api('drive', 'v3', creds)
            new = sheets.execute(drive.files().copy(fileId=original_id, supportsAllDrives=True,
                body={'name': 'Job Application Tracker consolidation verification ' + store.now()}, fields='id'))
            if new['id'] == original_id:
                raise ValueError('Copy returned source identity.')
            config.SPREADSHEET_ID = new['id']
            config.STATE = config.LOG / 'consolidation-test' / new['id']
            print('Verification copy: https://docs.google.com/spreadsheets/d/' + new['id'] + '/edit', flush=True)
        with sheets.write_lock():
            print(json.dumps(migrate(client)), flush=True)
    finally:
        config.SPREADSHEET_ID, config.STATE = original_id, original_state


if __name__ == '__main__':
    main()
