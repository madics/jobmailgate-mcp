import json
import logging
import os
import secrets
import threading
import uuid
import webbrowser
import re
from datetime import datetime, timezone
from flask import Flask, abort, redirect, render_template_string, request, url_for
from . import store, workbook, proposals, matching

app = Flask(__name__)
logging.getLogger('werkzeug').setLevel(logging.ERROR)
key = secrets.token_urlsafe(32)
port = int(os.environ.get('JOB_STATUS_REVIEW_PORT', '8765'))

TEMPLATE = '''<!doctype html><html lang="sr"><meta charset="utf-8"><meta name="referrer" content="no-referrer"><title>Job Application Tracker — pregled</title>
<style>body{font:16px system-ui;max-width:1100px;margin:2rem auto;padding:0 1rem;color:#17212b}article,section{border:1px solid #cbd4dd;padding:1rem;margin:1rem 0;border-radius:.5rem}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f3f5f7;padding:1rem}button,input,select{font:inherit;padding:.4rem}label{display:block;margin:.6rem 0}small{color:#566}details{margin:.5rem 0}</style>
<h1>Pregled prijava</h1><p>Agent analizira odabrane mejlove i može upisati validirane izmene bez dodatne potvrde. Ovaj pregled i ručne ispravke su opcioni.</p>
{% if error %}<p role="alert">{{error}}</p>{% endif %}
{% if inactive %}<h2>Oglasi koji više nisu prepoznati</h2><p>Ako je neki oglas izmenjen, izaberite njegov novi red tek nakon što proverite da su to isti oglas.</p>{% for j in inactive %}<form method="post" action="{{url_for('reconcile')}}"><input type="hidden" name="key" value="{{key}}"><input type="hidden" name="old_id" value="{{j.id}}"><label>{{j.company}} — {{j.title}} → <select name="new_id" required><option value="">Izaberite novi red</option>{% for new in identity_options %}<option value="{{new.id}}">{{new.company}} — {{new.title}} (red {{new.row}})</option>{% endfor %}</select></label><button>Potvrdi da je isti oglas</button></form>{% endfor %}{% endif %}
{% if choices %}<form method="get" action="{{url_for('index')}}"><input type="hidden" name="key" value="{{key}}"><label>Izaberi oglas za pregled <select name="job_id">{% for option in choices %}<option value="{{option.id}}" {% if option.id == selected_id %}selected{% endif %}>{{option.company}} — {{option.title}} (red {{option.row}})</option>{% endfor %}</select></label><button>Prikaži oglas</button></form>{% else %}<p>Još nema pretraženih oglasa.</p>{% endif %}
{% for job in jobs %}<article><h2>{{job.company}} — {{job.title}}</h2><p>Trenutni status u tabeli: {{job.status or 'nije upisan'}} · red {{job.row}} · {% if job.scanned %}pretraga obavljena{% else %}pretraga nije obavljena{% endif %}</p>
{% if job.header_count %}<p>Agentu je dostupno {{job.header_count}} zaglavlja kandidata; povezano sa prijavama: {{job.agent_count}}.</p>{% endif %}
<details><summary>Istorija obrada i upisa</summary>
{% for run in job.runs %}<p>Obrada {{run.created_at}}: {{run.state}}{% if run.error %} — {{run.error}}{% endif %}</p>{% endfor %}
{% for item in job.proposal_history %}<p>Predlog {{item.created_at}}: {{item.state}}</p>{% endfor %}
{% for item in job.write_history %}<p>Grupni upis {{item.created_at}}: {{item.outcome}} · {{item.id}}</p>{% endfor %}
</details>
{% if job.excluded_count %}<p>{{job.excluded_count}} ranijih kandidata bez utvrđene veze je sklonjeno iz pregleda. {% if show_excluded %}<a href="{{url_for('index', key=key, job_id=job.id)}}">Sakrij ih</a>{% else %}<a href="{{url_for('index', key=key, job_id=job.id, show_excluded=1)}}">Prikaži ih</a>{% endif %}</p>{% endif %}
{% if job.messages %}<form method="post" action="{{url_for('review')}}"><input type="hidden" name="key" value="{{key}}"><input type="hidden" name="job_id" value="{{job.id}}">
<p>Ovo su ranije sačuvani kandidati iz prethodnog režima pregleda. Po želji ih možete ručno povezati; u novom režimu agent sam razvrstava novopronađene kandidate.</p>
<button type="button" onclick="this.form.querySelectorAll('[data-match=matched][data-state=pending] select[data-action]').forEach(x => x.value='approve')">Predloži odobravanje svih podudaranja</button><small> Ovaj izbor možete promeniti pre konačne potvrde.</small>
{% for m in job.messages %}{% if m.classification == 'excluded' and (loop.first or loop.previtem.classification != 'excluded') %}<details><summary>Raniji kandidati bez utvrđene veze: {{job.excluded_count}} — otvori samo ako želiš da ih pregledaš</summary>{% endif %}{% if m.classification == 'excluded' %}<details><summary>{{m.subject}}</summary>{% endif %}<section data-match="{{m.classification}}" data-state="{{m.state}}"><h3>{{m.subject}}</h3><p>{{m.from_}} · {{m.date}} · {{m.state_label}}</p>
<p><strong>{{m.match_label}}</strong> — {{m.reason}}</p>
<details><summary>Prikaži sadržaj poruke</summary><pre>{{m.clean_body or '(Nema dostupnog tekstualnog sadržaja.)'}}</pre><small>Prikaz skriva HTML oznake, linkove i prepoznate promotivne delove. Originalna poruka ostaje sačuvana.</small></details>{% if m.attachments %}<p>Prilozi: {{m.attachments}}</p>{% endif %}
<label>Odluka <select data-action name="action_{{m.id}}"><option value="keep">Bez promene</option><option value="approve">Odobri i poveži</option><option value="reject">Odbij / povuci</option></select></label>
<label>Postojeća prijava <select name="case_{{m.id}}"><option value="">Izaberite ili unesite novi naziv</option>{% for c in job.cases %}<option value="{{c.id}}" {% if c.id == m.case_id or c.id == m.suggested_case %}selected{% endif %}>{{c.label}}</option>{% endfor %}</select></label>
<label>Naziv nove prijave <input name="new_{{m.id}}" placeholder="npr. prijava mart 2025" value="{{m.suggested_label}}"></label><small>Naziv je predlog na osnovu vremenske linije; pre potvrde proverite da li poruke zaista pripadaju istoj prijavi.</small></section>{% if m.classification == 'excluded' %}</details>{% if loop.last %}</details>{% endif %}{% endif %}{% endfor %}
<button>Potvrdi raspored za oglas</button></form>{% elif job.scanned and not job.header_count %}<p>Pretraga nije pronašla kandidate; to ne dokazuje da prijava nije poslata.</p>{% elif not job.scanned %}<p>Ovaj oglas još nije pretražen.</p>{% endif %}
{% for p in job.proposals %}<section><h3>Predlog izmena tabele</h3><p>Prikazani predlog zamenjuje faze navedenih prijava. Proverite izvore, datume i status.</p><pre>{{p.body}}</pre><form method="post" action="{{url_for('apply_proposal')}}"><input type="hidden" name="key" value="{{key}}"><input type="hidden" name="job_id" value="{{job.id}}"><input type="hidden" name="proposal_id" value="{{p.id}}"><button>Potvrdi i upiši u tabelu</button></form>{% if p.outcome in ('sending', 'uncertain') %}<p>Ishod prethodnog upisa je neizvestan. Proveri stvarno stanje u Google tabeli pre zatvaranja predloga. Ova radnja ne ponavlja niti poništava upis.</p><form method="post" action="{{url_for('resolve_sheets')}}"><input type="hidden" name="key" value="{{key}}"><input type="hidden" name="job_id" value="{{job.id}}"><input type="hidden" name="proposal_id" value="{{p.id}}"><button>Proverio sam tabelu — zatvori neizvestan predlog</button></form>{% endif %}</section>{% endfor %}</article>{% endfor %}</html>'''

@app.before_request
def guard():
    if request.remote_addr not in ('127.0.0.1', '::1') or request.host not in (f'127.0.0.1:{port}', f'localhost:{port}'):
        abort(403)
    supplied = request.args.get('key', '') if request.method == 'GET' else request.form.get('key', '')
    if not secrets.compare_digest(supplied, key):
        abort(403)

@app.get('/')
def index():
    all_jobs, inactive = workbook.refresh()
    with store.connection() as con:
        visible_ids = {row['job_id'] for row in con.execute('SELECT job_id FROM scans WHERE completed_at IS NOT NULL UNION SELECT job_id FROM messages UNION SELECT job_id FROM proposals UNION SELECT job_id FROM run_jobs')}
        choices = [j for j in all_jobs if j['id'] in visible_ids]
        selected_id = request.args.get('job_id') or (choices[0]['id'] if choices else None)
        if selected_id and not any(j['id'] == selected_id for j in choices):
            abort(404)
        jobs = [j for j in choices if j['id'] == selected_id]
        for job in jobs:
            job['scanned'] = bool(con.execute('SELECT 1 FROM scans WHERE job_id=? AND completed_at IS NOT NULL', (job['id'],)).fetchone())
            job['header_count'] = con.execute('SELECT count(*) AS n FROM header_candidates WHERE job_id=? AND active=1', (job['id'],)).fetchone()['n']
            job['agent_count'] = con.execute('SELECT count(*) AS n FROM agent_assignments WHERE job_id=?', (job['id'],)).fetchone()['n']
            job['cases'] = [dict(r) for r in con.execute('SELECT * FROM cases WHERE job_id=? ORDER BY created_at', (job['id'],))]
            job['proposals'] = [dict(r) for r in con.execute("SELECT p.*,d.outcome FROM proposals p LEFT JOIN document_proposals d ON p.id=d.proposal_id WHERE p.job_id=? AND p.state='pending'", (job['id'],))]
            job['runs'] = [dict(r) for r in con.execute('SELECT r.state,r.error,o.created_at FROM run_jobs r JOIN operation_runs o ON o.id=r.run_id WHERE r.job_id=? ORDER BY o.created_at DESC LIMIT 20', (job['id'],))]
            job['proposal_history'] = [dict(r) for r in con.execute('SELECT id,state,created_at FROM proposals WHERE job_id=? ORDER BY created_at DESC LIMIT 20', (job['id'],))]
            job['write_history'] = [dict(r) for r in con.execute('SELECT b.id,b.outcome,b.created_at FROM write_batches b JOIN json_each(b.proposal_ids) j JOIN proposals p ON p.id=j.value WHERE p.job_id=? ORDER BY b.created_at DESC LIMIT 20', (job['id'],))]
            job['messages'] = []
            for r in con.execute('SELECT m.*,a.classification,a.signals,a.version FROM messages m LEFT JOIN candidate_assessments a ON a.job_id=m.job_id AND a.message_id=m.message_id WHERE m.job_id=? ORDER BY json_extract(m.snapshot,\'$.internal_date\')', (job['id'],)):
                msg = json.loads(r['snapshot'])
                headers = {h['name'].lower(): h['value'] for h in msg.get('headers', [])}
                msg.update(state=r['state'], case_id=r['case_id'], subject=headers.get('subject','(bez naslova)'), from_=headers.get('from',''), date=headers.get('date',''))
                classification, signals = (r['classification'], json.loads(r['signals'])) if r['classification'] and r['version'] == matching.VERSION else matching.classify(job, msg, all_jobs)
                if r['state'] == 'approved' and classification == 'excluded':
                    classification = 'ambiguous'
                msg['clean_body'] = matching.body_text(msg, job)
                msg['classification'] = classification
                msg['match_label'] = {'matched':'Oglas i rola se podudaraju', 'ambiguous':'Potrebna provera', 'excluded':'Nije utvrđena veza'}[classification]
                reasons = []
                if signals.get('company'): reasons.append('pominje firmu')
                if signals.get('role'): reasons.append('pominje naziv role')
                if signals.get('ad_identifier'): reasons.append('sadrži identifikator oglasa')
                if signals.get('other_roles') or signals.get('different_ad_id'): reasons.append('može se odnositi na drugi oglas ili rolu')
                if signals.get('same_title_other_ads') and not signals.get('ad_identifier'): reasons.append('više oglasa ima isti naziv role')
                if signals.get('approved_thread'): reasons.append('poruka je u odobrenoj prepisci')
                msg['reason'] = ', '.join(reasons) or 'nema prepoznate firme, role ni identifikatora'
                msg['state_label'] = {'pending':'čeka odluku', 'approved':'odobreno', 'rejected':'odbijeno'}.get(r['state'], r['state'])
                job['messages'].append(msg)
            thread_cases = {}
            for m in job['messages']:
                if m['state'] == 'approved' and m['case_id']:
                    thread_cases.setdefault(m['thread_id'], set()).add(m['case_id'])
            thread_dates = {}
            for m in job['messages']:
                if m.get('internal_date'):
                    day = datetime.fromtimestamp(int(m['internal_date']) / 1000, timezone.utc).date().isoformat()
                    thread_dates.setdefault(m['thread_id'], day)
            anchors = []
            for m in job['messages']:
                if m['classification'] == 'excluded' or not m.get('internal_date'):
                    continue
                subject = m['subject'].casefold()
                if re.search(r'application (?:was sent|sent|received|submitted)|thanks for applying|thank you for applying|prijava (?:poslata|primljena)', subject):
                    timestamp = int(m['internal_date'])
                    if not anchors or timestamp - anchors[-1] > 21 * 86400000:
                        anchors.append(timestamp)
            for m in job['messages']:
                candidates = thread_cases.get(m['thread_id'], set())
                m['suggested_case'] = next(iter(candidates)) if len(candidates) == 1 and not m['case_id'] else None
                prior = [anchor for anchor in anchors if anchor <= int(m.get('internal_date') or 0)]
                if prior and not m['case_id'] and not m['suggested_case']:
                    anchor_date = datetime.fromtimestamp(prior[-1] / 1000, timezone.utc).date().isoformat()
                    m['suggested_label'] = 'Prijava ' + anchor_date
                else:
                    m['suggested_label'] = ('Prepiska ' + thread_dates.get(m['thread_id'], '') + ' ' + m['thread_id'][-6:]) if not m['case_id'] and not m['suggested_case'] else ''
            job['messages'].sort(key=lambda msg: (msg['classification'] == 'excluded', int(msg.get('internal_date') or 0)))
            job['excluded_count'] = sum(msg['classification'] == 'excluded' for msg in job['messages'])
            if request.args.get('show_excluded') != '1':
                job['messages'] = [msg for msg in job['messages'] if msg['classification'] != 'excluded' or msg['state'] == 'approved']
    return render_template_string(TEMPLATE, jobs=jobs, choices=choices, identity_options=all_jobs, selected_id=selected_id,
                                  show_excluded=request.args.get('show_excluded') == '1', inactive=inactive,
                                  key=key, error=request.args.get('error'))

@app.post('/review')
def review():
    job_id = request.form.get('job_id', '')
    workbook.job(job_id)
    with store.connection() as con:
        rows = con.execute('SELECT * FROM messages WHERE job_id=?', (job_id,)).fetchall()
        existing = {r['id'] for r in con.execute('SELECT id FROM cases WHERE job_id=?', (job_id,))}
        new_cases = {}
        for row in rows:
            action = request.form.get('action_' + row['message_id'], 'keep')
            if action == 'keep':
                continue
            if action not in ('approve', 'reject'):
                abort(400)
            case_id = None
            if action == 'approve':
                case_id = request.form.get('case_' + row['message_id'], '')
                label = request.form.get('new_' + row['message_id'], '').strip()
                if case_id and case_id not in existing:
                    abort(400)
                if not case_id and label:
                    if len(label) > 120:
                        abort(400)
                    if label not in new_cases:
                        new_cases[label] = uuid.uuid4().hex
                        con.execute('INSERT INTO cases VALUES(?,?,?,?)', (new_cases[label], job_id, label, store.now()))
                    case_id = new_cases[label]
                if not case_id:
                    abort(400, 'Each approved email must have an application.')
            con.execute('UPDATE messages SET state=?, case_id=? WHERE job_id=? AND message_id=?', ('approved' if action == 'approve' else 'rejected', case_id, job_id, row['message_id']))
            con.execute('DELETE FROM agent_assignments WHERE job_id=? AND message_id=?', (job_id, row['message_id']))
            con.execute('DELETE FROM deliveries WHERE job_id=? AND message_id=?', (job_id, row['message_id']))
            store.audit('review_decision', job_id=job_id, message_id=row['message_id'], action=action, case_id=case_id)
    return redirect(url_for('index', key=key, job_id=job_id))

@app.post('/reconcile')
def reconcile():
    try:
        workbook.reconcile(request.form.get('old_id', ''), request.form.get('new_id', ''))
        return redirect(url_for('index', key=key))
    except ValueError as exc:
        return redirect(url_for('index', key=key, error=str(exc)))

@app.post('/apply')
def apply_proposal():
    try:
        proposals.apply(request.form.get('proposal_id', ''))
        return redirect(url_for('index', key=key, job_id=request.form.get('job_id', '')))
    except (ValueError, OSError, PermissionError) as exc:
        return redirect(url_for('index', key=key, job_id=request.form.get('job_id', ''), error=str(exc)))

@app.post('/resolve-sheets')
def resolve_sheets():
    from . import config, sheets
    if config.BACKEND != 'sheets':
        abort(400)
    try:
        sheets.resolve_uncertain(request.form.get('proposal_id', ''))
        return redirect(url_for('index', key=key, job_id=request.form.get('job_id', '')))
    except (ValueError, OSError) as exc:
        return redirect(url_for('index', key=key, error=str(exc)))

def run():
    url = f'http://127.0.0.1:{port}/?key=' + key
    threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    print('Starting local review in browser.', flush=True)
    app.run(host='127.0.0.1', port=port, debug=False, use_reloader=False)
