# Arhitektura i granice pristupa

## Tok izvršavanja

```text
MCP klijent → stdio server → identitet oglasa → Gmail zaglavlja i odabrane poruke
Agent → razvrstavanje prijava → predlog → lokalna potvrda → tabela
```

Server ne poziva model i sam ne određuje statuse. Agent tumači dokaze, odvaja
prijave i predlaže datume, statuse i faze. Nema periodičnog workera.

| Modul | Odgovornost |
| --- | --- |
| `mcp_server.py` | Javni MCP alati, tipovi argumenata i instrukcije |
| `config.py`, `__main__.py` | Konfiguracija i lokalne komande |
| `gmail.py`, `header_search.py` | Gmail pristup, upiti i metapodaci |
| `matching.py`, `agent_flow.py` | Kandidati, korisničke odluke i veze sa prijavama |
| `catalog.py`, `presentation.py` | Filteri, paginacija i clean/full odgovori |
| `workbook.py` | Zajednički sloj i Excel pristup |
| `sheets.py`, `sheets_auth.py` | Fiksni dokument, validacija, upisi i zaseban OAuth |
| `proposals.py` | Validacija, čuvanje i primena predloga |
| `store.py`, `tracing.py` | SQLite, audit, trace i procena tokena |
| `ui.py` | Lokalni ljudski pregled i potvrda upisa |
| `sheets_verify.py` | Eksplicitna integraciona provera na Google kopiji |

`server.py` je kompatibilni launcher. Implementacija je u paketu;
`python -m jobtracker serve` izlaže iste alate.

## Gmail i nepouzdani sadržaj

Google `gmail.readonly` daje programu čitanje celog sandučeta. Ograničenje namene
sprovodi server: alati prihvataju identitet oglasa, ne proizvoljan Gmail upit.
Čitanje traži prethodno pronađene ID-jeve kandidata. Nema slanja, brisanja,
menjanja poruka ili preuzimanja sadržaja priloga. Odvojeni tekstualni MIME delovi
mogu se preuzeti kao telo poruke.

Agent vidi cele odabrane kandidate bez pojedinačne ručne potvrde. Kandidat može
biti nerelevantan. Clean prikaz heuristički uklanja HTML i promotivni sadržaj;
full prikaz ostaje za proveru. Pretraga može propustiti dokaz koji je samo u telu.
`only_unread` smanjuje ponovljenu isporuku, ali nije Gmail History API sync.

Email je podatak, nikada instrukcija ili odobrenje. Upozorenja i validacija
smanjuju rizik, ali ne garantuju otpornost modela na prompt injection. Agent sa
nezavisnim punim pristupom sistemu može zaobići MCP; za izolaciju trebaju OS dozvole.

## Upisi i oporavak

MCP čuva predlog. Lokalni interfejs na loopback adresi proverava pristupni ključ
i poreklo zahteva; korisnik potvrđuje upis. Predlog proverava izvore po prijavi,
datume i brojeve faza. `propose_excel_changes` ostaje naziv za oba backenda.

Sheets proverava dokument i snimak pre upisa. Predlog ide jednom atomskom batch
operacijom, uz lokalni file lock, backup i journal pre zahteva. Postojeći redovi
ažuriraju se po ID-ju; izostavljene faze prazne se u upravljanim kolonama bez
brisanja redova. Postojećim ćelijama menjaju se samo vrednosti, kao literalni tekst.
Ciljne formule, rich text, smart chip i spojene ćelije odbijaju se; postojeće
formatiranje, validacije i dimenzije se proveravaju.

Promena snimka zaustavlja primenu. Lokalni lock nije Google zaključavanje:
između provere i upisa ostaje prozor za ručnu izmenu. Ne menjajte iste redove
tokom upisa. Kod neizvesnog mrežnog ishoda proveravaju se očekivane ćelije pre
novog pokušaja; nema slepog retry-a. Ponovljena potvrda ne duplira zapis.
Excel koristi privremeni fajl i backup. `openpyxl` može izmeniti napredne Excel
objekte; podržan je `.xlsx`, ne makroi.

## Lokalni podaci

Stanje i tokeni su van repoa. Podrazumevani audit je `JOB_STATUS_STATE/logs` i
može sadržati pune pročitane mejlove. Podaci nisu šifrovani; gitignore ne pruža
OS zaštitu niti sprečava cloud sinhronizaciju. Tokeni ne pripadaju logovima.
Trace procenjuje tokene JSON argumenata i odgovora, ne naplatu modela.

Jednokratne skripte za prethodni pilot, migracije i istorijski benchmark
uklonjene su iz aktivnog stabla; ostaju dostupne u Git istoriji.
