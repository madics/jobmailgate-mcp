# Job Application Tracker MCP

Lokalni MCP server za praćenje prijava kroz Gmail i Google Sheets ili Excel.
Agent pregleda zaglavlja, čita odabrane poruke i povezuje ih sa prijavama.
Statusi i faze upisuju se nakon korisnikove potvrde kroz lokalni interfejs.

## Setup

Potrebni su Python 3.13+, [uv](https://docs.astral.sh/uv/) i Google OAuth klijent
za desktop aplikaciju. Iz korena repozitorijuma:

```powershell
uv sync --locked
Copy-Item job-status.example.json job-status.json
```

Kopirajte konfiguraciju samo pri prvom podešavanju. Za Sheets u lokalnom
`job-status.json` postavite:

```json
{
  "backend": "sheets",
  "spreadsheet_id": "ID_VASEG_GOOGLE_SHEETS_DOKUMENTA"
}
```

U Google Cloud projektu uključite Gmail API, Google Drive API, Google Sheets API
i Google Picker API. U test režimu dodajte nalog kao test korisnika.
Preuzmite OAuth JSON za **Desktop app**, pa jednom autorizujte pristup:

```powershell
$env:GOOGLE_CLIENT_SECRET = 'C:\putanja\client_secret.json'
uv run python -m jobtracker auth
uv run python -m jobtracker sheets-auth
uv run python -m jobtracker sheets-check
```

Sheets autorizacija otvara izbor podešenog dokumenta. Tokeni se čuvaju lokalno;
sledeća pokretanja ih koriste dok Google ne zatraži novu autorizaciju.
Za Excel, zasebne OAuth klijente i rešavanje grešaka pogledajte
[setup i konfiguraciju](docs/setup.md).

## Povezivanje sa MCP klijentom

Klijent pokreće projektni Python sa apsolutnom putanjom do `server.py`, preko
**stdio** transporta. Primer Codex TOML zapisa:

```toml
[mcp_servers.job-status]
command = 'C:\putanja\job-application-tracker-mcp\.venv\Scripts\python.exe'
args = ['C:\putanja\job-application-tracker-mcp\server.py']
```

`server.py` je kompatibilni launcher; implementacija je u
`jobtracker/mcp_server.py`. Iz korena repoa koristi se i
`uv run python -m jobtracker serve`. Server čeka MCP zahteve; nije HTTP servis.
Posle izmena koda ili registracije restartujte MCP vezu.

Za pregled i potvrđivanje predloga pokrenite zasebno:

```powershell
uv run python -m jobtracker review
```

Interfejs prikazuje lokalni URL sa pristupnim ključem. Agent predlaže izmene
kroz MCP, a korisnik ih potvrđuje kroz ovaj interfejs.

## Struktura

```text
jobtracker/              Implementacija servera, integracija i lokalnog pregleda
  mcp_server.py          MCP alati i instrukcije agentu
  __main__.py            Setup, serve i review komande
server.py                Launcher za postojeće MCP konfiguracije
tests/                   Testovi bez pristupa ličnom Google nalogu
docs/                    Setup, alati i arhitektura
job-status.example.json  Primer lokalne konfiguracije
pyproject.toml           Python zahtevi i zavisnosti
uv.lock                  Zaključane verzije zavisnosti
```

## Razvoj i provera

```powershell
uv run python -m jobtracker --help
uv run python -m unittest discover -s tests -v
```

Opt-in komanda `uv run python -m jobtracker sheets-verify` pravi novu Google
kopiju i testira upise **samo na kopiji**. Proverava vrednosti, formatiranje i
ponovljenu potvrdu; kopija ostaje za vizuelni pregled.

- [Setup, putanje i autorizacija](docs/setup.md)
- [MCP alati, argumenti, odgovori i tracing](docs/tools.md)
- [Arhitektura, granice pristupa i upisi](docs/architecture.md)

Gmail OAuth dozvoljava čitanje celog naloga, a ograničenje pretrage na oglase
sprovodi server. Logovi mogu sadržati cele pročitane poruke. Lokalni podaci,
aktivna konfiguracija i kredencijali ne pripadaju Git istoriji.
