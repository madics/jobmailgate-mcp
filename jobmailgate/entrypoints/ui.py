import logging
import os
import secrets
import threading
import webbrowser
from typing import Any

from flask import Flask, abort, redirect, render_template_string, request, url_for

from jobmailgate import proposals, workbook

app = Flask(__name__)
logging.getLogger("werkzeug").setLevel(logging.ERROR)
key = secrets.token_urlsafe(32)
port = int(
    os.environ.get("JOBMAILGATE_REVIEW_PORT", os.environ.get("JOB_STATUS_REVIEW_PORT", "8765"))
)

TEMPLATE = """<!doctype html><html lang="sr"><meta charset="utf-8"><meta name="referrer" content="no-referrer"><title>JobMailGate MCP — pregled</title>
<style>body{font:16px system-ui;max-width:1100px;margin:2rem auto;padding:0 1rem;color:#17212b}article,section{border:1px solid #cbd4dd;padding:1rem;margin:1rem 0;border-radius:.5rem}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f3f5f7;padding:1rem}button,input,select{font:inherit;padding:.4rem}label{display:block;margin:.6rem 0}small{color:#566}details{margin:.5rem 0}</style>
<h1>JobMailGate MCP — pregled prijava</h1><p>Agent analizira odabrane mejlove i može upisati validirane izmene bez dodatne potvrde. Ovaj pregled i ručne ispravke su opcioni.</p>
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
{% for p in job.proposals %}<section><h3>Predlog izmena tabele</h3><p>Prikazani predlog zamenjuje faze navedenih prijava. Proverite izvore, datume i status.</p><pre>{{p.body}}</pre><form method="post" action="{{url_for('apply_proposal')}}"><input type="hidden" name="key" value="{{key}}"><input type="hidden" name="job_id" value="{{job.id}}"><input type="hidden" name="proposal_id" value="{{p.id}}"><button>Potvrdi i upiši u tabelu</button></form>{% if p.outcome in ('sending', 'uncertain') %}<p>Ishod prethodnog upisa je neizvestan. Proveri stvarno stanje u Google tabeli pre zatvaranja predloga. Ova radnja ne ponavlja niti poništava upis.</p><form method="post" action="{{url_for('resolve_sheets')}}"><input type="hidden" name="key" value="{{key}}"><input type="hidden" name="job_id" value="{{job.id}}"><input type="hidden" name="proposal_id" value="{{p.id}}"><button>Proverio sam tabelu — zatvori neizvestan predlog</button></form>{% endif %}</section>{% endfor %}</article>{% endfor %}</html>"""


@app.before_request
def guard() -> None:
    if request.remote_addr not in ("127.0.0.1", "::1") or request.host not in (
        f"127.0.0.1:{port}",
        f"localhost:{port}",
    ):
        abort(403)
    supplied = (
        request.args.get("key", "") if request.method == "GET" else request.form.get("key", "")
    )
    if not secrets.compare_digest(supplied, key):
        abort(403)


@app.get("/")
def index() -> Any:
    from jobmailgate.application import review as service

    try:
        context = service.context(
            request.args.get("job_id"), request.args.get("show_excluded") == "1"
        )
    except ValueError as exc:
        abort(404, str(exc))
    return render_template_string(TEMPLATE, **context, key=key, error=request.args.get("error"))


@app.post("/review")
def review() -> Any:
    from jobmailgate.application import review as service

    job_id = request.form.get("job_id", "")
    try:
        service.correct(job_id, request.form)
    except ValueError as exc:
        abort(400, str(exc))
    return redirect(url_for("index", key=key, job_id=job_id))


@app.post("/reconcile")
def reconcile() -> Any:
    try:
        workbook.reconcile(request.form.get("old_id", ""), request.form.get("new_id", ""))
        return redirect(url_for("index", key=key))
    except ValueError as exc:
        return redirect(url_for("index", key=key, error=str(exc)))


@app.post("/apply")
def apply_proposal() -> Any:
    try:
        proposals.apply(request.form.get("proposal_id", ""))
        return redirect(url_for("index", key=key, job_id=request.form.get("job_id", "")))
    except (ValueError, OSError, PermissionError) as exc:
        return redirect(
            url_for("index", key=key, job_id=request.form.get("job_id", ""), error=str(exc))
        )


@app.post("/resolve-sheets")
def resolve_sheets() -> Any:
    from jobmailgate import config, sheets

    if config.BACKEND != "sheets":
        abort(400)
    try:
        sheets.resolve_uncertain(request.form.get("proposal_id", ""))
        return redirect(url_for("index", key=key, job_id=request.form.get("job_id", "")))
    except (ValueError, OSError) as exc:
        return redirect(url_for("index", key=key, error=str(exc)))


def run() -> None:
    url = f"http://127.0.0.1:{port}/?key=" + key
    threading.Timer(1.0, webbrowser.open, args=(url,)).start()
    print("Starting local review in browser.", flush=True)
    app.run(host="127.0.0.1", port=port, debug=False, use_reloader=False)
