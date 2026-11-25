import hashlib
import re
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from openpyxl import load_workbook
from . import config, store

CATALOG = ContextVar('catalog_snapshot', default=None)


@contextmanager
def catalog_scope(entries):
    token = CATALOG.set(entries)
    try:
        yield
    finally:
        CATALOG.reset(token)

def fingerprint():
    if config.BACKEND == 'sheets':
        from . import sheets
        return sheets.digest(sheets.snapshot())
    return hashlib.sha256(config.WORKBOOK.read_bytes()).hexdigest()

def rows():
    if config.BACKEND == 'sheets':
        from . import sheets
        return sheets.rows()
    wb = load_workbook(config.WORKBOOK, read_only=True, data_only=True)
    try:
        sheet = wb.worksheets[0]
        headers = [str(x or '').strip().casefold() for x in next(sheet.values)[:4]]
        if headers[:2] != ['firma', 'naslov oglasa ili rola']:
            raise ValueError('First sheet must start with Firma and Naslov oglasa ili rola columns.')
        result = []
        for n, row in enumerate(sheet.iter_rows(min_row=2, values_only=True), 2):
            company, title, url, status = (list(row[:4]) + [None]*4)[:4]
            if company and title:
                result.append({'row': n, 'company': str(company).strip(), 'title': str(title).strip(),
                               'url': str(url or '').strip(), 'status': str(status or '').strip()})
        return result
    finally:
        wb.close()

def norm(value):
    return re.sub(r'\s+', ' ', value.strip()).casefold()

def refresh():
    if CATALOG.get() is not None:
        return CATALOG.get(), []
    entries = rows()
    keys = [(norm(r['company']), norm(r['title']), norm(r['url'])) for r in entries]
    if len(keys) != len(set(keys)):
        raise ValueError('Duplicate company/title/link rows require manual resolution.')
    with store.connection() as con:
        old = con.execute('SELECT * FROM jobs').fetchall()
        by_key = {(norm(x['company']), norm(x['title']), norm(x['url'])): x for x in old}
        con.execute('UPDATE jobs SET active=0')
        for entry, key in zip(entries, keys):
            match = by_key.get(key)
            entry['id'] = match['id'] if match else uuid.uuid4().hex
            con.execute('INSERT INTO jobs(id,company,title,url,row_number,active) VALUES(?,?,?,?,?,1) '
                        'ON CONFLICT(id) DO UPDATE SET row_number=excluded.row_number,active=1',
                        (entry['id'], entry['company'], entry['title'], entry['url'], entry['row']))
        inactive = [dict(row) for row in con.execute('SELECT * FROM jobs WHERE active=0')]
    return entries, inactive

def job(job_id):
    entries, _ = refresh()
    found = [r for r in entries if r['id'] == job_id]
    if len(found) != 1:
        raise ValueError('Job not found in current workbook or needs identity reconciliation.')
    return found[0]

def reconcile(old_id, new_id):
    """Human-confirmed identity change; preserve the old id and all history."""
    entries, _ = refresh()
    target = next((r for r in entries if r['id'] == new_id), None)
    if not target or old_id == new_id:
        raise ValueError('Invalid replacement job.')
    with store.connection() as con:
        old = con.execute('SELECT * FROM jobs WHERE id=? AND active=0', (old_id,)).fetchone()
        if not old:
            raise ValueError('The previous job must be inactive.')
        for table in ('messages', 'cases', 'scans', 'proposals', 'header_candidates', 'candidate_reads', 'agent_assignments'):
            if con.execute(f'SELECT 1 FROM {table} WHERE job_id=? LIMIT 1', (new_id,)).fetchone():
                raise ValueError('The replacement already has data; automatic merge is unsafe.')
        con.execute('DELETE FROM jobs WHERE id=?', (new_id,))
        con.execute('UPDATE jobs SET company=?,title=?,url=?,row_number=?,active=1 WHERE id=?',
                    (target['company'], target['title'], target['url'], target['row'], old_id))
    store.audit('identity_reconciled', old_id=old_id, replaced_id=new_id, new_job=target)

def application_history(job_id):
    job(job_id)
    if config.BACKEND == 'sheets':
        from . import sheets
        return sheets.application_history(job_id)
    wb = load_workbook(config.WORKBOOK, read_only=True, data_only=True)
    try:
        result = []
        for sheet in wb.worksheets:
            if sheet.title != 'Prijave' and not (sheet.title.startswith('Faza ') and sheet.title[5:].isdigit()):
                continue
            rows = sheet.iter_rows(values_only=True)
            headers = list(next(rows, []))
            if len(headers) < 2 or headers[:2] != ['ID prijave', 'ID oglasa']:
                raise ValueError(f'Incompatible managed sheet {sheet.title}.')
            for row in rows:
                if len(row) >= 2 and row[1] == job_id:
                    result.append({'sheet': sheet.title, 'values': dict(zip(headers, row))})
        return result
    finally:
        wb.close()
