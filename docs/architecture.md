# Arhitektura i granice pristupa

## Tok izvršavanja

```text
MCP klijent → stdio server → identitet oglasa → Gmail zaglavlja i odabrane poruke
Agent → razvrstavanje prijava → predlog → apply_changes → tabela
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
| `ui.py` | Opcioni lokalni pregled i ručne ispravke |
| `runs.py`, `mail_cache.py` | Trajni tokovi, analiza i keš prema Gmail nalogu |
| `batch.py` | Relevantni konflikti, grupni upisi i oporavak |
| `clients.py`, `metrics.py` | API sesije i merenja po fazama |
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

## Grupna pretraga i analiza

`search_jobs` učitava katalog jednom. Identični generisani upiti izvršavaju se
jednom po toku, a zaglavlja i originalna tela koriste lokalni keš prema nalogu
i ID-ju. Upiti ponovo proveravaju celu podešenu istoriju ID-jeva; nema globalnog
Gmail skeniranja niti vremenskog preseka koji bi izostavio naknadno uvezenu staru
poruku. Povezane niti proveravaju se u minimalnom formatu; nepoznati ID-jevi
dobijaju zaglavlja. Keš nikada ne daje novu dozvolu pristupa za drugi oglas.

Čitanje i završena analiza imaju odvojenu evidenciju. `complete_job_analysis`
beleži odluku, a `needs_attention` ostaje za ponovnu obradu. `proposal_created`
zahteva uspešno primenjen predlog iz istog toka. `facts_json` razdvaja relevantne
prijave i obrazložene nerelevantne poruke. Poznati datumi, izvori, faze i ostale
navedene vrednosti proveravaju se prema sačuvanim redovima pre završetka.
Status bez promene ne opravdava izostavljanje datuma. Verziona tabela
`analysis_receipts` čuva potvrdu provere; stare odluke bez nje ne isključuju
kandidate. `mode='cached'` i `cache_only=true` omogućavaju oporavak bez Gmail
klijenta ili mrežnog preuzimanja poruka. Novo razvrstavanje, predlog metapodataka,
ponovna analiza i neuspešna provera završetka uklanjaju prethodnu potvrdu za
obuhvaćene poruke, tako da prekid ne može sakriti nezavršen upis. Pending predlozi
vraćaju se u narednom sažetku.
`reconcile` ponovo uključuje sve kandidate. `review_status` vraća poslednje
tokove i pending predloge. API klijenti dele se unutar operacije, ne globalno.

## Upisi i oporavak

MCP čuva predlog i primenjuje ga kroz `apply_changes` bez dodatne ručne potvrde.
Opcioni lokalni interfejs proverava ključ i poreklo zahteva. Predlog proverava
izvore po prijavi, datume i faze. `propose_excel_changes` važi za oba backenda.
Dvosmisleni zaključci zahtevaju napomenu i izvore; pravilo odbijanja posle 30
dana važi samo na izričit korisnikov zahtev, nije automatska politika servera.

Sheets katalog čita samo potrebne kolone glavnog lista; istorija samo vrednosti
upravljanih listova. Istorija i predlozi dele snimak unutar toka. Pre upisa se
čitaju novo stanje i prezentacija ciljnih ćelija. Skriveni arhivski listovi i
celokupno formatiranje nisu deo redovnog toka.

V2 predlog poredi identitet i relevantne prethodne vrednosti prijave i faza.
Pomeranje reda je dozvoljeno kada se identitet jednoznačno ponovo pronađe.
Promena nepovezanog reda ne poništava predlog. Stari predlozi zadržavaju staru
proveru celog dokumenta i ne pretvaraju se automatski u nove predloge.

Ispravni predlozi idu u atomskim grupama do 50 oglasa i 1 MiB JSON zahteva,
uz lokalni file lock, backup i journal pre zahteva. Jedan oglas se ne deli;
konfliktni oglasi se preskaču. Postojeći redovi
ažuriraju se po ID-ju; izostavljene faze prazne se u upravljanim kolonama bez
brisanja redova. Postojećim ćelijama menjaju se samo vrednosti, kao literalni tekst.
Ciljne formule, rich text, smart chip i spojene ćelije odbijaju se; postojeće
formatiranje ciljnih ćelija se proverava. Potpuno poređenje svih listova,
validacija i dimenzija radi zasebna komanda `sheets-verify` na probnoj kopiji.
Hyperlink se obnavlja u istom zahtevu da automatsko linkovanje ne menja izgled.

Neizvestan upis zaustavlja naredne grupe. Lokalni lock nije Google zaključavanje:
između provere i upisa ostaje prozor za ručnu izmenu. Ne menjajte iste redove
tokom upisa. Kod neizvesnog mrežnog ishoda proveravaju se očekivane ćelije pre
novog pokušaja; nema slepog retry-a. Ponovljena primena ne duplira zapis.
Excel priprema grupu u memoriji i koristi jednu zamenu privremenog fajla i backup.
Postojeći zapisi menjaju se po ID-ju bez brisanja redova. `openpyxl` može izmeniti napredne Excel
objekte; podržan je `.xlsx`, ne makroi.

## Lokalni podaci

Stanje i tokeni su van repoa. Podrazumevani audit je `JOB_STATUS_STATE/logs` i
može sadržati pune pročitane mejlove. Podaci nisu šifrovani; gitignore ne pruža
OS zaštitu niti sprečava cloud sinhronizaciju. Tokeni ne pripadaju logovima.
Trace procenjuje tokene JSON argumenata i odgovora, ne naplatu modela.
Merenja faza uključuju API pozive, keš pogotke i veličinu dekodiranog JSON-a,
koja nije mera kompresovanog mrežnog prenosa. Plain i HTML delovi mejla čiste
se odvojeno i spajaju bez ponovljenih redova, uz očuvanje originala.

Jednokratne skripte za prethodni pilot, migracije i istorijski benchmark
uklonjene su iz aktivnog stabla; ostaju dostupne u Git istoriji.
