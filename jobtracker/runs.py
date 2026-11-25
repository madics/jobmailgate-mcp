"""Durable discovery and explicit analysis checkpoints, independent of delivery."""
import json
import uuid
from contextlib import contextmanager
from . import agent_flow, analysis, clients, config, gmail, mail_cache, metrics, store, workbook


def source_identity():
    return config.workspace_id(config.BACKEND, config.WORKBOOK, config.SPREADSHEET_ID)


def identifiers(values, label):
    if (not isinstance(values, list) or not 1 <= len(values) <= 500
            or any(not isinstance(x, str) or not x or len(x) > 256 for x in values)
            or len(set(values)) != len(values)):
        raise ValueError(f'{label} must contain 1–500 unique IDs.')


@contextmanager
def scope(run_id='', job_id=''):
    if not run_id:
        with clients.session():
            yield
        return
    with store.connection() as con:
        row = con.execute('SELECT catalog,source_id,account FROM operation_runs WHERE id=?', (run_id,)).fetchone()
        member = con.execute('SELECT 1 FROM run_jobs WHERE run_id=? AND job_id=?', (run_id, job_id)).fetchone() if job_id else True
    if not row or not member:
        raise ValueError('Unknown run or job outside run scope.')
    if row['source_id'] != source_identity() or row['account'] != mail_cache.account_key():
        raise ValueError('Run belongs to another document or Gmail authorization. Start a new run.')
    with clients.session(), workbook.catalog_scope(json.loads(row['catalog'])):
        yield


def call(run_id, job_id, function, *args, **kwargs):
    with scope(run_id, job_id):
        return function(*args, **kwargs)


def document(run_id, client=None):
    from . import sheets
    with store.connection() as con:
        row = con.execute('SELECT document_id,snapshot FROM run_documents WHERE run_id=?', (run_id,)).fetchone()
    if row:
        if row['document_id'] != config.SPREADSHEET_ID:
            raise ValueError('Run belongs to another document.')
        return json.loads(row['snapshot'])
    data = sheets.working_data(client)
    with store.connection() as con:
        con.execute('INSERT OR IGNORE INTO run_documents VALUES(?,?,?)', (run_id, config.SPREADSHEET_ID, json.dumps(data)))
    return data


def history(run_id, job_id):
    if not run_id or config.BACKEND != 'sheets':
        return call(run_id, job_id, workbook.application_history, job_id)
    from . import sheets
    with scope(run_id, job_id):
        result = []
        for sheet in document(run_id)['sheets']:
            if sheets.managed_name(sheet['properties']['title']):
                rows = sheets.sheet_rows(sheet, 8)
                result.extend({'sheet':sheet['properties']['title'], 'values':dict(zip(rows[0],r))}
                              for r in rows[1:] if r[1] == job_id)
        return result


def status(run_id):
    with scope(run_id), store.connection() as con:
        row=con.execute('SELECT summary,mode FROM operation_runs WHERE id=?',(run_id,)).fetchone()
        saved=json.loads(row['summary']) if row['summary'] else {'run_id':run_id,'mode':row['mode'],'results':[]}
        by_id={r['job_id']:r for r in saved['results']}
        jobs=con.execute('SELECT job_id,state,error,candidate_ids FROM run_jobs WHERE run_id=? ORDER BY rowid',(run_id,)).fetchall()
        saved['results']=[{**by_id.get(j['job_id'],{'job_id':j['job_id'],'analysis_candidates':len(json.loads(j['candidate_ids']))}),
                           'state':j['state'], **({'error':j['error']} if j['error'] else {})} for j in jobs]
        return saved


def search_jobs(job_ids, mode='updates'):
    identifiers(job_ids, 'job_ids')
    if mode not in ('updates', 'reconcile', 'cached'):
        raise ValueError('mode must be updates, reconcile or cached.')
    run_id = uuid.uuid4().hex
    results = []
    with metrics.collect() as measurements:
        entries, _ = workbook.refresh()
        by_id = {j['id']: j for j in entries}
        if any(jid not in by_id for jid in job_ids):
            raise ValueError('All jobs must belong to the current catalog.')
        with store.connection() as con:
            con.execute('INSERT INTO operation_runs(id,catalog,mode,created_at,source_id,account) VALUES(?,?,?,?,?,?)',
                        (run_id, json.dumps(entries), mode, store.now(), source_identity(), mail_cache.account_key()))
            con.executemany('INSERT INTO run_jobs(run_id,job_id) VALUES(?,?)', [(run_id, jid) for jid in job_ids])
        session = None if mode == 'cached' else {'users': gmail.service().users(), 'queries': {}, 'threads': {}}
        with workbook.catalog_scope(entries):
            for jid in job_ids:
                try:
                    if mode == 'cached':
                        # Previously scoped candidates only; never create a Gmail client.
                        with store.connection() as con:
                            count = con.execute('SELECT count(*) FROM header_candidates h JOIN mail_cache c '
                                'ON c.message_id=h.message_id AND c.account=? WHERE h.job_id=? AND h.active=1 '
                                'AND (c.metadata IS NOT NULL OR c.body IS NOT NULL)', (mail_cache.account_key(), jid)).fetchone()[0]
                        found = {'total': count}
                    else:
                        found = agent_flow.search(jid, limit=100, _session=session)
                    with store.connection() as con:
                        rows = con.execute("SELECT h.message_id FROM header_candidates h WHERE h.job_id=? AND h.active=1 "
                            "AND NOT EXISTS(SELECT 1 FROM messages m WHERE m.job_id=h.job_id AND m.message_id=h.message_id AND m.state='rejected') "
                            "AND (?<>'cached' OR EXISTS(SELECT 1 FROM mail_cache c WHERE c.message_id=h.message_id AND c.account=? AND (c.metadata IS NOT NULL OR c.body IS NOT NULL))) "
                            "AND (?='reconcile' OR NOT EXISTS(SELECT 1 FROM analysis_results a JOIN analysis_receipts v "
                            "ON v.job_id=a.job_id AND v.message_id=a.message_id AND v.account=a.account "
                            "WHERE a.job_id=h.job_id AND a.message_id=h.message_id AND a.account=? AND v.version=? "
                            "AND a.outcome IN ('no_change','proposal_created')))",
                            (jid, mode, mail_cache.account_key(), mode, mail_cache.account_key(), analysis.VERSION)).fetchall()
                        ids = [r['message_id'] for r in rows]
                        if mode == 'reconcile':
                            con.executemany('DELETE FROM analysis_receipts WHERE job_id=? AND message_id=? AND account=?',
                                            [(jid, mid, mail_cache.account_key()) for mid in ids])
                        con.execute("UPDATE run_jobs SET candidate_ids=?,state='discovered' WHERE run_id=? AND job_id=?",
                                    (json.dumps(ids), run_id, jid))
                        pending = [r['id'] for r in con.execute("SELECT id FROM proposals WHERE job_id=? AND state='pending'", (jid,))]
                    results.append({'job_id': jid, 'total_candidates': found['total'], 'analysis_candidates': len(ids),
                                    'pending_proposal_ids': pending, 'state': 'discovered'})
                except Exception as exc:
                    with store.connection() as con:
                        con.execute("UPDATE run_jobs SET state='error',error=? WHERE run_id=? AND job_id=?", (str(exc), run_id, jid))
                    results.append({'job_id': jid, 'state': 'error', 'error': str(exc)})
        with store.connection() as con:
            unique = con.execute('SELECT count(DISTINCT h.message_id) AS n FROM header_candidates h JOIN run_jobs r ON h.job_id=r.job_id WHERE r.run_id=? AND h.active=1', (run_id,)).fetchone()['n']
        measurements['unique_messages'] = unique
    result = {'run_id': run_id, 'mode': mode, 'results': results, 'metrics': measurements}
    with store.connection() as con:
        con.execute('UPDATE operation_runs SET summary=? WHERE id=?', (json.dumps(result), run_id))
    store.audit('run_discovery_completed', **result)
    return result


def list_headers(run_id, job_id, offset=0, limit=50, only_unread=False):
    agent_flow._page(offset, limit)
    with scope(run_id, job_id):
        with store.connection() as con:
            row = con.execute('SELECT candidate_ids FROM run_jobs WHERE run_id=? AND job_id=?', (run_id, job_id)).fetchone()
        selected = set(json.loads(row['candidate_ids']))
        # Existing paginator remains authoritative for manual rejections and delivery state.
        all_headers, page = [], 0
        while True:
            response = agent_flow.list_headers(job_id, page, 100, only_unread)
            all_headers.extend(x for x in response['candidates'] if x['metadata']['id'] in selected)
            if response['next_offset'] is None:
                break
            page = response['next_offset']
        total = len(all_headers)
        return {'run_id': run_id, 'job_id': job_id, 'total': total, 'candidates': all_headers[offset:offset+limit],
                'next_offset': offset+limit if offset+limit < total else None}


def complete(run_id, job_id, message_ids, outcome, note='', facts_json=''):
    if outcome not in ('no_change', 'proposal_created', 'needs_attention'):
        raise ValueError('Invalid analysis outcome.')
    if not isinstance(note, str) or len(note) > 4000:
        raise ValueError('Invalid analysis note.')
    if not isinstance(message_ids, list) or len(message_ids) != len(set(message_ids)) or any(not isinstance(x, str) for x in message_ids):
        raise ValueError('message_ids must be unique message IDs.')
    with scope(run_id, job_id):
        with store.connection() as con:
            row = con.execute('SELECT candidate_ids,state FROM run_jobs WHERE run_id=? AND job_id=?', (run_id, job_id)).fetchone()
            ids = set(json.loads(row['candidate_ids']))
            if row['state'] == 'error' or not set(message_ids) <= ids:
                raise ValueError('Analysis must refer to successfully discovered run candidates.')
            applied = con.execute("SELECT 1 FROM proposal_context c JOIN proposals p ON p.id=c.proposal_id WHERE c.run_id=? AND p.job_id=? AND p.state='applied'", (run_id, job_id)).fetchone()
            # An interrupted or rejected new analysis must not inherit an old receipt.
            con.executemany('DELETE FROM analysis_receipts WHERE job_id=? AND message_id=? AND account=?',
                            [(job_id, mid, mail_cache.account_key()) for mid in message_ids])
            if message_ids:
                con.execute("UPDATE run_jobs SET state='pending' WHERE run_id=? AND job_id=?", (run_id, job_id))
        if outcome == 'proposal_created' and not applied:
            raise ValueError('Apply the proposal successfully before completing with proposal_created.')
        facts = {}
        if message_ids and outcome != 'needs_attention':
            try:
                parsed = json.loads(facts_json)
            except (ValueError, TypeError) as exc:
                raise ValueError('facts_json is required: save relevant dates/sources even when status is unchanged.') from exc
            saved = history(run_id, job_id) if isinstance(parsed, dict) and parsed.get('cases') else []
            facts = analysis.validate(job_id, message_ids, facts_json, saved)
        with store.connection() as con:
            for mid in message_ids:
                con.execute('INSERT OR REPLACE INTO analysis_results VALUES(?,?,?,?,?,?,?)',
                            (job_id, mid, outcome, note, run_id, store.now(), mail_cache.account_key()))
                if outcome != 'needs_attention':
                    con.execute('INSERT OR REPLACE INTO analysis_receipts VALUES(?,?,?,?,?,?)',
                                (job_id, mid, mail_cache.account_key(), analysis.VERSION, json.dumps(facts, ensure_ascii=False), store.now()))
            done = {r['message_id'] for r in con.execute("SELECT a.message_id FROM analysis_results a JOIN analysis_receipts v "
                "ON a.job_id=v.job_id AND a.message_id=v.message_id AND a.account=v.account "
                "WHERE a.job_id=? AND a.account=? AND v.version=? AND a.outcome IN ('no_change','proposal_created')",
                (job_id, mail_cache.account_key(), analysis.VERSION))}
            state = 'completed' if ids <= done else 'pending'
            if outcome == 'needs_attention':
                state = 'needs_attention'
            con.execute('UPDATE run_jobs SET state=? WHERE run_id=? AND job_id=?', (state, run_id, job_id))
    store.audit('analysis_completed', run_id=run_id, job_id=job_id, message_ids=message_ids, outcome=outcome, note=note, facts=facts, version=analysis.VERSION)
    return {'run_id': run_id, 'job_id': job_id, 'state': state, 'remaining': len(ids-done)}
