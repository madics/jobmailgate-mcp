"""Proposal validation and legacy writes; V2 writes use the journaled batch layer."""
import json
import os
import shutil
import uuid
from datetime import date, datetime
from pathlib import Path
from openpyxl import load_workbook
from . import config, store, workbook

CASE_HEADERS = ['ID prijave', 'ID oglasa', 'Firma', 'Rola', 'Datum prijave', 'Status', 'Izvori', 'Napomena']
STAGE_HEADERS = ['ID prijave', 'ID oglasa', 'Firma', 'Rola', 'Datum dodele', 'Opis', 'Izvori', 'Napomena']

def validate(job_id, payload):
    job = workbook.job(job_id)
    if not isinstance(payload, dict) or not isinstance(payload.get('cases'), list):
        raise ValueError('Proposal must contain a cases array.')
    with store.connection() as con:
        cases = {r['id'] for r in con.execute('SELECT id FROM cases WHERE job_id=?', (job_id,))}
        approved = {(r['case_id'], r['message_id']) for r in con.execute("SELECT case_id,message_id FROM messages WHERE job_id=? AND state='approved'", (job_id,))}
        approved.update((r['case_id'], r['message_id']) for r in con.execute("""SELECT a.case_id,a.message_id FROM agent_assignments a WHERE a.job_id=? AND NOT EXISTS (SELECT 1 FROM messages m WHERE m.job_id=a.job_id AND m.message_id=a.message_id AND m.state IN ('approved','rejected'))""", (job_id,)))
    seen = set()
    def text(value, limit=2000):
        if value is not None and (not isinstance(value, str) or len(value) > limit):
            raise ValueError('Invalid text field')
    def day(value):
        if value:
            date.fromisoformat(value)
    def sources(case, values):
        if not isinstance(values, list) or any((case, x) not in approved for x in values):
            raise ValueError('Each source must be an agent-assigned or manually approved message for that application.')
    text(payload.get('job_status'))
    for item in payload['cases']:
        cid = item.get('id')
        if cid not in cases or cid in seen:
            raise ValueError('Unknown or duplicate application id.')
        seen.add(cid)
        for field in ('status', 'note'):
            text(item.get(field))
        day(item.get('applied_date'))
        sources(cid, item.get('sources', []))
        stage_numbers = set()
        for stage in item.get('stages', []):
            n = stage.get('number')
            if not isinstance(n, int) or isinstance(n, bool) or n < 1 or n > 100 or n in stage_numbers:
                raise ValueError('Stage numbers must be unique integers from 1 to 100.')
            stage_numbers.add(n)
            day(stage.get('assigned_date'))
            text(stage.get('description')); text(stage.get('note'))
            sources(cid, stage.get('sources', []))
    return job

def create(job_id, payload):
    job = validate(job_id, payload)
    proposal_id = uuid.uuid4().hex
    snapshot = None
    if config.BACKEND == 'sheets':
        from . import sheets
        snapshot = sheets.snapshot()
        sheets.prepare(snapshot, job, payload)  # validate the full intended write before staging
        digest = sheets.digest(snapshot)
    else:
        digest = workbook.fingerprint()
    with store.connection() as con:
        con.execute('INSERT INTO proposals VALUES(?,?,?,?,?,?)', (proposal_id, job_id, json.dumps(payload, ensure_ascii=False), digest, 'pending', store.now()))
        if snapshot is not None:
            con.execute('INSERT INTO document_proposals(proposal_id,document_id,snapshot,trace_id) VALUES(?,?,?,?)',
                        (proposal_id, config.SPREADSHEET_ID, json.dumps(snapshot, ensure_ascii=False), store.TRACE_ID.get()))
    store.audit('proposal_created', job_id=job_id, proposal_id=proposal_id, proposal=payload)
    return proposal_id

def safe(value):
    # Excel treats a leading equals sign as a formula; other prefixes are dangerous in CSV exports.
    if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@')):
        return "'" + value
    return value

def sheet_with_headers(wb, name, headers):
    if name in wb:
        ws = wb[name]
        found = [ws.cell(1, i+1).value for i in range(len(headers))]
        if found != headers:
            raise ValueError(f'Existing sheet {name} has incompatible headers; no changes made.')
    else:
        ws = wb.create_sheet(name)
        ws.append(headers)
        ws.freeze_panes = 'A2'
        ws.auto_filter.ref = f'A1:H1'
        for column in ('A','B','C','D','E','F','G','H'):
            ws.column_dimensions[column].width = 25
    return ws

def apply(proposal_id):
    with store.connection() as con:
        modern = con.execute('SELECT 1 FROM proposal_context WHERE proposal_id=? AND version=2', (proposal_id,)).fetchone()
    if modern:
        from . import batch
        result = batch.apply_changes([proposal_id])['results'][0]
        if result['state'] != 'applied':
            raise ValueError(result.get('error', 'Proposal was not applied.'))
        return str(config.STATE)
    if config.BACKEND == 'sheets':
        from . import sheets
        return sheets.apply(proposal_id)
    with store.connection() as con:
        row = con.execute("SELECT * FROM proposals WHERE id=? AND state='pending'", (proposal_id,)).fetchone()
    if not row:
        raise ValueError('Proposal does not exist or is no longer pending.')
    payload = json.loads(row['body'])
    job = validate(row['job_id'], payload)
    if workbook.fingerprint() != row['workbook_hash']:
        raise ValueError('Workbook changed since proposal; create a new proposal.')
    if config.WORKBOOK.suffix.lower() != '.xlsx':
        raise ValueError('Only .xlsx workbooks are supported.')
    wb = load_workbook(config.WORKBOOK)
    timestamp = datetime.now().strftime('%Y%m%d-%H%M%S-%f')
    backup = config.WORKBOOK.with_name(config.WORKBOOK.stem + '.' + timestamp + '.backup.xlsx')
    temporary = config.WORKBOOK.with_name(config.WORKBOOK.stem + '.' + uuid.uuid4().hex + '.tmp.xlsx')
    try:
        sheet = wb.worksheets[0]
        actual = [str(sheet.cell(job['row'], n).value or '').strip() for n in (1,2,3)]
        if actual != [job['company'], job['title'], job['url']]:
            raise ValueError('Job row changed since proposal.')
        # Empty job_status means no change; this protects unrelated existing statuses.
        if payload.get('job_status'):
            sheet.cell(job['row'], 4).value = safe(payload['job_status'])
        case_sheet = sheet_with_headers(wb, 'Prijave', CASE_HEADERS)
        proposed_ids = {item['id'] for item in payload['cases']}
        for ws in [case_sheet] + [s for s in wb.worksheets if s.title.startswith('Faza ') and s.title[5:].isdigit()]:
            expected = CASE_HEADERS if ws == case_sheet else STAGE_HEADERS
            if [ws.cell(1,i+1).value for i in range(len(expected))] != expected:
                raise ValueError(f'Incompatible sheet {ws.title}.')
            for r in range(ws.max_row, 1, -1):
                if ws.cell(r, 1).value in proposed_ids:
                    ws.delete_rows(r)
        for item in payload['cases']:
            case_sheet.append([safe(x) for x in [item['id'], job['id'], job['company'], job['title'], item.get('applied_date'), item.get('status'), ', '.join(item.get('sources', [])), item.get('note')]])
            for stage in item.get('stages', []):
                ws = sheet_with_headers(wb, 'Faza ' + str(stage['number']), STAGE_HEADERS)
                ws.append([safe(x) for x in [item['id'], job['id'], job['company'], job['title'], stage.get('assigned_date'), stage.get('description'), ', '.join(stage.get('sources', [])), stage.get('note')]])
        wb.save(temporary)
        # Detect edits made while the temporary copy was being prepared.
        if workbook.fingerprint() != row['workbook_hash']:
            raise ValueError('Workbook changed during preparation; no changes made.')
        shutil.copy2(config.WORKBOOK, backup)
        os.replace(temporary, config.WORKBOOK)
        with store.connection() as con:
            con.execute("UPDATE proposals SET state='applied' WHERE id=? AND state='pending'", (proposal_id,))
        store.audit('proposal_applied', proposal_id=proposal_id, backup=str(backup))
        return str(backup)
    finally:
        wb.close()
        if temporary.exists():
            temporary.unlink()
