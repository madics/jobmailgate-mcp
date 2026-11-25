"""Validated, journaled group writes. No human-confirmation gate is imposed here."""
import copy
import hashlib
import json
import os
import shutil
import uuid
from filelock import FileLock
from openpyxl import load_workbook
from openpyxl.cell.rich_text import CellRichText
from . import config, mail_cache, metrics, proposals, runs, sheets, store, workbook

MAX_BYTES = 1024 * 1024


def locate(data, job):
    matches = [r for r in sheets.rows(data) if all(workbook.norm(r[k]) == workbook.norm(job[k]) for k in ('company', 'title', 'url'))]
    if len(matches) != 1:
        raise ValueError('Job identity is missing or duplicated in the current document.')
    return dict(matches[0], id=job['id'])


def relevant(data, job, payload):
    current = locate(data, job)
    main = sheets.main_sheet(data)
    ids = {c['id'] for c in payload['cases']}
    result = {'document_id': config.SPREADSHEET_ID, 'sheet_id': main['properties']['sheetId'],
              'identity': [workbook.norm(current[k]) for k in ('company', 'title', 'url')],
              'header': sheets.sheet_rows(main, 4)[0], 'records': {}}
    if payload.get('job_status'):
        result['status'] = sheets.cell_map(main).get((current['row']-1, 3), {}).get('userEnteredValue', {})
    for s in data['sheets']:
        if sheets.managed_name(s['properties']['title']):
            records = sheets.sheet_rows(s, 8)
            selected = [r for r in records[1:] if r[0] in ids]
            if selected:
                result['records'][str(s['properties']['sheetId'])] = {'name': s['properties']['title'], 'header': records[0], 'rows': sorted(selected, key=lambda r: str(r[0]))}
    return result


def create(job_id, payload, run_id=''):
    with runs.scope(run_id, job_id):
        job = proposals.validate(job_id, payload)
        if config.BACKEND == 'sheets':
            client = sheets.service()
            data = runs.document(run_id, client) if run_id else sheets.working_data(client)
            job = locate(data, job)
            baseline = relevant(data, job, payload)
            # Presentation is always checked fresh immediately before a write. Standalone
            # proposals additionally check it here; a run shares its values-only baseline.
            if not run_id:
                sheets.target_presentation(data, [(job, payload)], client)
            with metrics.measure('prepare'):
                sheets.prepare(data, job, payload)
        else:
            baseline = excel_relevant(job, payload)
        pid = uuid.uuid4().hex
        with store.connection() as con:
            con.execute('INSERT INTO proposals VALUES(?,?,?,?,?,?)', (pid, job_id, json.dumps(payload, ensure_ascii=False), '', 'pending', store.now()))
            con.execute('INSERT INTO proposal_context VALUES(?,?,?,?)', (pid, run_id or None, 2, json.dumps(baseline, ensure_ascii=False)))
            for case in payload['cases']:
                sources = set(case.get('sources', []))
                for stage in case.get('stages', []):
                    sources.update(stage.get('sources', []))
                con.executemany('DELETE FROM analysis_receipts WHERE job_id=? AND message_id=? AND account=?',
                                [(job_id, mid, mail_cache.account_key()) for mid in sources])
    store.audit('proposal_created', job_id=job_id, proposal_id=pid, run_id=run_id, proposal=payload, version=2)
    return pid


def advance(data, plan):
    """Simulate value/structure changes so later jobs allocate distinct append rows."""
    by_id = {s['properties']['sheetId']: s for s in data['sheets']}
    for req in plan['requests']:
        if 'addSheet' in req:
            props = copy.deepcopy(req['addSheet']['properties'])
            s = {'properties': props, 'data': []}
            data['sheets'].append(s)
            by_id[props['sheetId']] = s
        elif 'appendDimension' in req:
            q = req['appendDimension']
            by_id[q['sheetId']]['properties']['gridProperties']['rowCount'] += q['length']
    for write in plan['writes']:
        by_id[write['sheet_id']].setdefault('data', []).append({'startRow': write['row'], 'startColumn': write['column'],
            'rowData': [{'values': [{'userEnteredValue': copy.deepcopy(v)} for v in write['values']]}]})


def combined(plans):
    return {key: [item for plan in plans for item in plan[key]] for key in ('requests', 'writes', 'additions')}


def encoded_size(plan):
    return len(json.dumps({'requests': plan['requests'], 'includeSpreadsheetInResponse': False}, ensure_ascii=False).encode('utf-8'))


def finish_batch(bid, ids, outcome):
    with store.connection() as con:
        con.execute('UPDATE write_batches SET outcome=? WHERE id=?', (outcome, bid))
        if outcome in ('applied', 'applied_format_changed'):
            con.executemany("UPDATE proposals SET state='applied' WHERE id=?", [(pid,) for pid in ids])
            # Other resumed runs may have cached the same missing dates too.
            # Proposal conflict baselines remain in proposal_context, independently.
            con.execute('DELETE FROM run_documents WHERE document_id=?', (config.SPREADSHEET_ID,))
    store.audit('batch_write_result', batch_id=bid, proposal_ids=ids, outcome=outcome)


def verify_presentation(client, before, plan):
    originals = {s['properties']['sheetId']: sheets.cell_map(s) for s in before['sheets']}
    capacities = {s['properties']['sheetId']:s['properties']['gridProperties']['rowCount'] for s in before['sheets']}
    writes = [w for w in plan['writes'] if w['sheet_id'] in originals and w['row'] < capacities[w['sheet_id']]]
    if not writes:
        return True
    after = sheets.filtered(client, [{'sheetId':w['sheet_id'], 'startRowIndex':w['row'], 'endRowIndex':w['row']+1,
                                     'startColumnIndex':w['column'], 'endColumnIndex':w['column']+len(w['values'])} for w in writes], sheets.STYLE_FIELDS)
    current = {s['properties']['sheetId']: sheets.cell_map(s) for s in after['sheets']}
    properties = ('userEnteredFormat','dataValidation','note','textFormatRuns','chipRuns')
    for w in writes:
        for index in range(len(w['values'])):
            pos = (w['row'],w['column']+index)
            old = originals[w['sheet_id']].get(pos,{})
            new = current.get(w['sheet_id'],{}).get(pos,{})
            if {k:v for k,v in old.items() if k in properties} != {k:v for k,v in new.items() if k in properties}:
                return False
    return True


def recover(client):
    with store.connection() as con:
        rows = con.execute("SELECT * FROM write_batches WHERE document_id=? AND outcome IN ('sending','uncertain')", (config.SPREADSHEET_ID,)).fetchall()
    for row in rows:
        data = sheets.working_data(client)
        plan = json.loads(row['plan'])
        if not sheets.matches_plan(data, plan):
            raise ValueError('An unresolved batch write needs reconciliation; no further writes were sent. Batch: ' + row['id'])
        preserved = verify_presentation(client, json.loads(row['before_state']), plan)
        finish_batch(row['id'], json.loads(row['proposal_ids']), 'applied' if preserved else 'applied_format_changed')
        if not preserved:
            raise ValueError('Values were recovered, but target presentation changed. Inspect batch ' + row['id'])


def commit_chunk(client, before, ids, plan):
    bid = uuid.uuid4().hex
    backup = config.STATE / 'sheets-backups' / ('batch-' + bid + '.json')
    backup.parent.mkdir(parents=True, exist_ok=True)
    record = {'document_id': config.SPREADSHEET_ID, 'proposal_ids': ids, 'before': before, 'plan': plan, 'trace_id': store.TRACE_ID.get()}
    backup.write_text(json.dumps(record, ensure_ascii=False), encoding='utf-8')
    with store.connection() as con:
        con.execute('INSERT INTO write_batches VALUES(?,?,?,?,?,?,?,?)', (bid, config.SPREADSHEET_ID, json.dumps(ids),
                    json.dumps(before), json.dumps(plan), 'sending', store.TRACE_ID.get(), store.now()))
    store.audit('batch_write_started', batch_id=bid, proposal_ids=ids, backup=str(backup),
                ranges=[{k:v for k,v in w.items() if k != 'values'} for w in plan['writes']])
    failed = False
    try:
        with metrics.measure('sheets_write'):
            metrics.add('sheets_write_requests')
            sheets.execute(client.spreadsheets().batchUpdate(spreadsheetId=config.SPREADSHEET_ID,
                           body={'requests': plan['requests'], 'includeSpreadsheetInResponse': False}))
    except Exception:
        failed = True
        finish_batch(bid, ids, 'uncertain')
    try:
        with metrics.measure('write_verification'):
            after = sheets.working_data(client)
        if not sheets.matches_plan(after, plan):
            finish_batch(bid, ids, 'uncertain')
            raise ValueError('Batch write is not confirmed; no automatic replay. Batch: ' + bid)
    except Exception:
        finish_batch(bid, ids, 'uncertain')
        raise
    try:
        preserved = verify_presentation(client, before, plan)
    except Exception:
        finish_batch(bid, ids, 'uncertain')
        raise
    finish_batch(bid, ids, 'applied' if preserved else 'applied_format_changed')
    if not preserved:
        raise ValueError('Values saved, but target presentation changed. No replay; inspect batch ' + bid)
    return after, failed


def apply_changes(proposal_ids):
    runs.identifiers(proposal_ids, 'proposal_ids')
    with metrics.collect() as measurements:
        if config.BACKEND == 'xlsx':
            results = apply_excel(proposal_ids)
        else:
            with sheets.write_lock():
                results = apply_sheets(proposal_ids)
    by_id = {result['proposal_id']: result for result in results}
    return {'results': [by_id[pid] for pid in proposal_ids], 'metrics': measurements}


def load_proposals(ids):
    with store.connection() as con:
        return [dict(r) if r else None for pid in ids for r in [con.execute(
            'SELECT p.*,c.version,c.relevant FROM proposals p LEFT JOIN proposal_context c ON p.id=c.proposal_id WHERE p.id=?', (pid,)).fetchone()]]


def apply_sheets(ids):
    client = sheets.service()
    recover(client)
    with store.connection() as con:
        if con.execute("SELECT 1 FROM document_proposals d JOIN proposals p ON p.id=d.proposal_id WHERE d.document_id=? AND p.state='pending' AND d.outcome IN ('sending','uncertain')", (config.SPREADSHEET_ID,)).fetchone():
            raise ValueError('Resolve the legacy uncertain write before applying a new group.')
    records = load_proposals(ids)
    entries, _ = workbook.refresh()
    catalog = {j['id']: j for j in entries}
    results, eligible, seen = [], [], set()
    for pid, row in zip(ids, records):
        if row:
            if row['job_id'] in seen:
                raise ValueError('Only one proposal per job is allowed in a group.')
            seen.add(row['job_id'])
        if not row:
            results.append({'proposal_id': pid, 'state': 'error', 'error': 'Unknown proposal.'})
        elif row['state'] == 'applied':
            results.append({'proposal_id': pid, 'state': 'applied', 'replayed': False})
        elif row['state'] != 'pending':
            results.append({'proposal_id': pid, 'state': 'error', 'error': 'Proposal is not pending.'})
        else:
            eligible.append(row)
    # Legacy proposals retain their full-document check and are not silently converted.
    legacy = [r for r in eligible if r['version'] != 2]
    for row in legacy:
        try:
            sheets._apply_locked(row['id'])
            results.append({'proposal_id': row['id'], 'state': 'applied'})
        except Exception as exc:
            with store.connection() as con:
                unresolved = con.execute("SELECT 1 FROM document_proposals WHERE proposal_id=? AND outcome IN ('sending','uncertain')", (row['id'],)).fetchone()
            results.append({'proposal_id': row['id'], 'state': 'uncertain' if unresolved else 'conflict', 'error': str(exc)})
            if unresolved:
                reported = {result['proposal_id'] for result in results}
                return results + [{'proposal_id': r['id'], 'state': 'not_attempted'} for r in eligible if r['id'] not in reported]
    pending = [r for r in eligible if r['version'] == 2]
    while pending:
        current = sheets.working_data(client)
        valid = []
        with workbook.catalog_scope(entries):
            for row in pending[:50]:
                try:
                    payload = json.loads(row['body'])
                    job = locate(current, catalog[row['job_id']])
                    if relevant(current, job, payload) != json.loads(row['relevant']):
                        raise ValueError('Relevant job/application values changed; create a new proposal.')
                    proposals.validate(row['job_id'], payload)
                    valid.append((row, job, payload))
                except (ValueError, KeyError) as exc:
                    results.append({'proposal_id': row['id'], 'state': 'conflict', 'error': str(exc)})
        pending = pending[50:]
        if not valid:
            continue
        sheets.target_presentation(current, [(j,p) for _,j,p in valid], client)
        working = copy.deepcopy(current)
        plans, selected = [], []
        for index, (row, job, payload) in enumerate(valid):
            try:
                if relevant(current, job, payload) != json.loads(row['relevant']):
                    raise ValueError('Relevant values changed while reading target cells.')
                with metrics.measure('prepare'):
                    plan = sheets.prepare(working, job, payload)
                if encoded_size(combined(plans+[plan])) > MAX_BYTES:
                    if not plans:
                        results.append({'proposal_id': row['id'], 'state': 'error', 'error': 'Single proposal exceeds 1 MiB.'})
                        continue
                    pending = [r for r,_,_ in valid[index:]] + pending
                    break
                plans.append(plan)
                selected.append(row['id'])
                advance(working, plan)
            except ValueError as exc:
                results.append({'proposal_id': row['id'], 'state': 'conflict', 'error': str(exc)})
        if not selected:
            continue
        try:
            _, recovered = commit_chunk(client, current, selected, combined(plans))
            results.extend({'proposal_id': pid, 'state': 'applied', 'recovered_after_error': recovered} for pid in selected)
        except Exception as exc:
            with store.connection() as con:
                states = {r['id']:r['state'] for r in con.execute('SELECT id,state FROM proposals')}
            results.extend({'proposal_id': pid, 'state': 'applied_format_changed' if states.get(pid)=='applied' else 'uncertain', 'error': str(exc)} for pid in selected)
            results.extend({'proposal_id': r['id'], 'state': 'not_attempted'} for r in pending)
            break
    return results


def excel_relevant(job, payload, wb=None):
    own = wb is None
    wb = wb or load_workbook(config.WORKBOOK, rich_text=True)
    try:
        main = wb.worksheets[0]
        matches = [r for r in main.iter_rows(min_row=2) if all(workbook.norm(str(r[i].value or '')) == workbook.norm(job[k]) for i,k in enumerate(('company','title','url')))]
        if len(matches) != 1:
            raise ValueError('Job identity is missing or duplicated.')
        row = matches[0]
        result = {'identity': [str(c.value or '') for c in row[:3]], 'header': [c.value for c in main[1][:4]], 'records': {}}
        if payload.get('job_status'):
            result['status'] = row[3].value
        ids = {c['id'] for c in payload['cases']}
        for ws in wb.worksheets:
            if sheets.managed_name(ws.title):
                selected = [list(r[:8]) for r in ws.iter_rows(min_row=2, values_only=True) if r[0] in ids]
                if selected:
                    result['records'][ws.title] = sorted(selected, key=lambda r:str(r[0]))
        return result
    finally:
        if own:
            wb.close()


def apply_excel(ids):
    config.STATE.mkdir(parents=True, exist_ok=True)
    with FileLock(str(config.STATE/'excel-write.lock'), timeout=30):
        recover_excel()
        records = load_proposals(ids)
        pending = [r for r in records if r and r['state']=='pending']
        if len({r['job_id'] for r in pending}) != len(pending):
            raise ValueError('Only one proposal per job is allowed in a group.')
        results = []
        legacy = [r for r in pending if r['version'] != 2]
        for row in legacy:
            try:
                proposals.apply(row['id'])
                results.append({'proposal_id':row['id'], 'state':'applied'})
            except (ValueError, OSError) as exc:
                results.append({'proposal_id':row['id'], 'state':'conflict','error':str(exc)})
        entries, _ = workbook.refresh()
        fingerprint = workbook.fingerprint()
        wb = load_workbook(config.WORKBOOK, rich_text=True)
        applied = []
        temporary = config.WORKBOOK.with_name(config.WORKBOOK.stem+'.'+uuid.uuid4().hex+'.tmp.xlsx')
        try:
            with workbook.catalog_scope(entries):
                for pid,row in zip(ids,records):
                    if not row:
                        results.append({'proposal_id':pid,'state':'error','error':'Unknown proposal.'})
                        continue
                    if row in legacy:
                        continue
                    if row['state'] == 'applied':
                        results.append({'proposal_id':pid,'state':'applied','replayed':False})
                        continue
                    if row['state'] != 'pending':
                        results.append({'proposal_id':pid,'state':'error','error':'Proposal is not pending.'})
                        continue
                    try:
                        payload = json.loads(row['body'])
                        job = proposals.validate(row['job_id'], payload)
                        if excel_relevant(job,payload,wb) != json.loads(row['relevant']):
                            raise ValueError('Relevant values changed; create a new proposal.')
                        existing_sheets = set(wb.sheetnames)
                        try:
                            apply_excel_payload(wb, job, payload)
                        except Exception:
                            # Payload validation checks all target cells before changing
                            # existing values. Discard only empty sheets created in preparation.
                            for name in set(wb.sheetnames) - existing_sheets:
                                del wb[name]
                            raise
                        applied.append(pid)
                    except (ValueError, KeyError) as exc:
                        results.append({'proposal_id':pid,'state':'conflict','error':str(exc)})
            if applied:
                wb.save(temporary)
                if workbook.fingerprint() != fingerprint:
                    raise ValueError('Workbook changed during preparation; nothing was saved.')
                backup = config.WORKBOOK.with_name(config.WORKBOOK.stem+'.'+uuid.uuid4().hex+'.backup.xlsx')
                shutil.copy2(config.WORKBOOK, backup)
                # Sidecar enables recovery if the process exits immediately after replacement.
                journal = config.STATE / ('excel-batch-'+uuid.uuid4().hex+'.json')
                journal.write_text(json.dumps({'proposal_ids':applied,'workbook':str(config.WORKBOOK),'backup':str(backup),'before_hash':fingerprint,
                                              'after_hash': hashlib.sha256(temporary.read_bytes()).hexdigest(),'outcome':'sending','trace_id':store.TRACE_ID.get()}))
                os.replace(temporary, config.WORKBOOK)
                with store.connection() as con:
                    con.executemany("UPDATE proposals SET state='applied' WHERE id=?", [(pid,) for pid in applied])
                content=json.loads(journal.read_text())
                content['outcome']='applied'
                journal.write_text(json.dumps(content))
                results.extend({'proposal_id':pid,'state':'applied'} for pid in applied)
                store.audit('excel_batch_applied',proposal_ids=applied,backup=str(backup))
        finally:
            wb.close()
            temporary.unlink(missing_ok=True)
        return results


def recover_excel():
    """Recover a replacement completed before SQLite commit; never replay an uncertain file."""
    for path in sorted(config.STATE.glob('excel-batch-*.json')):
        journal=json.loads(path.read_text())
        if journal.get('outcome') != 'sending' or journal.get('workbook') != str(config.WORKBOOK):
            continue
        actual=workbook.fingerprint()
        if actual == journal['after_hash']:
            with store.connection() as con:
                con.executemany("UPDATE proposals SET state='applied' WHERE id=?",[(pid,) for pid in journal['proposal_ids']])
            journal['outcome']='applied'
        elif actual == journal['before_hash']:
            journal['outcome']='not_written'
        else:
            raise ValueError('Uncertain Excel replacement; inspect the workbook and journal before continuing.')
        path.write_text(json.dumps(journal))


def apply_excel_payload(wb, job, payload):
    main = wb.worksheets[0]
    edits = []
    if payload.get('job_status'):
        edits.append((main,job['row'],4,[payload['job_status']]))
    desired = {'Prijave':{}}
    ids = {c['id'] for c in payload['cases']}
    for item in payload['cases']:
        cid = item['id']
        desired['Prijave'][cid] = [cid,job['id'],job['company'],job['title'],item.get('applied_date'),item.get('status'),', '.join(item.get('sources',[])),item.get('note')]
        for s in item.get('stages',[]):
            desired.setdefault('Faza '+str(s['number']),{})[cid] = [cid,job['id'],job['company'],job['title'],s.get('assigned_date'),s.get('description'),', '.join(s.get('sources',[])),s.get('note')]
    for ws in wb.worksheets:
        if sheets.managed_name(ws.title):
            desired.setdefault(ws.title,{})
    for name, rows in desired.items():
        ws = proposals.sheet_with_headers(wb,name,proposals.CASE_HEADERS if name=='Prijave' else proposals.STAGE_HEADERS)
        indexes = {}
        for index, record in enumerate(ws.iter_rows(min_row=2,values_only=True),2):
            if record[0]:
                if record[0] in indexes:
                    raise ValueError('Duplicate application ID.')
                indexes[record[0]]=index
                if record[0] in ids and record[1] != job['id']:
                    raise ValueError('Application belongs to another job.')
        next_row = ws.max_row+1
        for cid in ids & indexes.keys():
            edits.append((ws,indexes[cid],1,rows.get(cid,['']*8)))
        for cid,values in rows.items():
            if cid not in indexes:
                edits.append((ws,next_row,1,values))
                next_row+=1
    for ws,r,c,values in edits:
        for i in range(len(values)):
            target = ws.cell(r,c+i)
            if target.data_type == 'f' or isinstance(target.value, CellRichText) or target.coordinate in ws.merged_cells:
                raise ValueError('A target cell contains a formula, rich text, or merged range.')
    for ws,r,c,values in edits:
        for i,value in enumerate(values):
            ws.cell(r,c+i).value = proposals.safe(value)
