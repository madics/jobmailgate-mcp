# Job Application Tracker MCP

Lokalni MCP server koji povezuje oglase iz Google Sheets ili Excel tabele sa
Gmail prepiskom. Coding agent pregleda poruke, razdvaja pokušaje prijave i
utvrđuje statuse, faze i datume. Validirane izmene upisuje kroz MCP bez dodatne
ručne potvrde. Lokalni interfejs za pregled je opcioni.

**Glavno uputstvo ispod je za Windows, PowerShell, Google Sheets i lokalni Codex.**
Ako koristiš Excel, prati [Excel varijantu](#excel-varijanta) umesto Sheets koraka.
Za macOS/Linux i druge MCP klijente pogledaj [druga okruženja](#druga-okruzenja).

## Navigacija

[Instalacija i repo](#instalacija) · [Google OAuth](#google-oauth) ·
[Odobravanje pristupa](#google-odobrenje) · [Codex povezivanje](#codex-povezivanje) ·
[Prvi rad](#prvi-rad) · [Rešavanje grešaka](#greske) · [Excel](#excel-varijanta)

## Kako sistem radi

```text
Codex pokreće lokalni MCP → MCP čita tabelu i pretražuje Gmail
Agent priprema izmene   → MCP proverava izvore i konflikte → grupni upis
```

Postoje tri odvojena podešavanja:

| Podešavanje | Čemu služi | Kada se radi |
| --- | --- | --- |
| `job-status.json` | Bira tvoju tabelu | Prvi setup ili promena izvora |
| Google OAuth | Daje lokalnom programu pristup tvom nalogu/dokumentu | Prvi setup i kada odobrenje istekne ili bude opozvano |
| Codex `config.toml` | Govori Codex-u kako da pokrene ovaj MCP | Prvi setup ili promena putanje |

Server ne poziva model i ne zahteva OpenAI API ključ. Potreban ti je zasebno
podešen MCP klijent sa modelom, npr. Codex. Google autorizaciju završavaš direktno
kod Google-a; Gmail i Sheets tokeni se čuvaju odvojeno na tvom računaru.

**Granice pristupa:** Gmail dozvola `gmail.readonly` na Google strani važi za celo
sanduče; server ograničava pretragu na oglase iz tabele. Za Sheets koristi
`drive.file` i dodatno prihvata samo podešeni dokument. Audit može sadržati cele
pročitane mejlove. [Detalji zaštite i ograničenja](docs/architecture.md).

## Pre nego što počneš

Potrebni su Google nalog sa Gmail-om, pravo izmene ciljne tabele, lokalni Codex
ili drugi MCP klijent i pristup browseru na istom računaru. Tabela ne mora biti
javna. Ako je Sheets na drugom nalogu, podeli ga nalogu koji ćeš autorizovati sa
pravom **Editor**; Gmail i Sheets mogu koristiti različite naloge.

Sve `powershell` blokove izvršavaj u **PowerShell terminalu**, red po red, bez
kopiranja oznaka oko blokova. Zadrži isti terminal do završetka autorizacije.
Kada je označeno „iz korena repoa”, terminal treba da bude u folderu koji sadrži
`pyproject.toml` i `server.py`. Ne nastavljaj posle greške dok je ne rešiš.

<a id="instalacija"></a>
## 1. Instaliraj alate

`uv` preuzima odgovarajući Python i priprema izolovano `.venv` okruženje za ovaj
projekat. Zato ne moraš ručno da instaliraš Python pakete niti aktiviraš `.venv`.

Ako nemaš `uv`, u PowerShell-u pokreni:

```powershell
winget install --id astral-sh.uv -e
```

Zatvori i ponovo otvori terminal, pa proveri:

```powershell
uv --version
```

**Uspeh:** dobiješ verziju, npr. `uv ...`. Ako nemaš `winget`, koristi
[zvanične alternativne načine instalacije uv-a](https://docs.astral.sh/uv/getting-started/installation/).
`uv` može instalirati i [konkretnu verziju Python-a](https://docs.astral.sh/uv/guides/install-python/).

Za kloniranje je potreban [Git](https://git-scm.com/downloads). Posle instalacije
proveri `git --version`, ili u sledećem koraku izaberi ZIP varijantu bez Git-a.

## 2. Preuzmi repo i otvori njegov folder

Na stranici ovog repoa izaberi **Code → HTTPS** i kopiraj adresu za kloniranje.
Ne koristi adresu Google Sheets dokumenta kao adresu repoa.

```powershell
$repoUrl = Read-Host 'Nalepi HTTPS adresu ovog Git repozitorijuma'
git clone $repoUrl job-application-tracker-mcp
Set-Location .\job-application-tracker-mcp
```

Ako je repo već preuzet, preskoči kloniranje i otvori njegov postojeći folder.
Alternativa bez Git-a: **Code → Download ZIP**, raspakuj arhivu, otvori taj folder
u Explorer-u i izaberi **Open in Terminal**. Važi i ako ti je neko već poslao ZIP.

Proveri da si na pravom mestu:

```powershell
Test-Path .\pyproject.toml
Test-Path .\server.py
```

**Uspeh:** obe komande vrate `True`. Izaberi stalnu lokaciju za repo; ako ga
kasnije premestiš, moraćeš da ažuriraš MCP putanje u koraku 9.

## 3. Pripremi Python okruženje

Iz korena repoa pokreni:

```powershell
uv python install 3.13
uv sync --locked
uv run python --version
uv run python -m jobtracker --help
```

**Uspeh:** Python je 3.13.x, a pomoć prikazuje `serve`, `auth`, `sheets-auth`,
`sheets-check`, `sheets-verify` i `review`. `uv sync` pravi `.venv` i instalira
verzije zavisnosti iz `uv.lock`. Ovaj korak još ne pristupa Gmail-u ili tabeli.

## 4. Pripremi Google Sheets dokument

MCP mora da prepozna kolone pre nego što dobije mogućnost upisa. Najjednostavnije
je da koristiš jedan list nazvan **jobs**, sa zaglavljima u prvom redu:

| Kolona | Zaglavlje | Primer vrednosti u drugom redu |
| --- | --- | --- |
| A | Firma | Primer kompanija |
| B | Naslov oglasa ili rola | Backend Engineer |
| C | Direktan link | Link do konkretnog oglasa |
| D | Status | Može ostati prazno |

Napravi dokument u Google Sheets-u ili prilagodi postojeći. Unesi bar jedan
stvarni oglas pre prve pretrage. Prve četiri kolone treba da budu baš navedenim
redosledom, bez naslova iznad zaglavlja ili spojenih ćelija u zaglavlju.
Dodatne kolone i postojeći izgled mogu ostati. Podržani su i nazivi `Pozicija`
i `Oglas`; detalji su u [referenci konfiguracije](docs/setup.md#struktura-tabele).

Jedan red predstavlja oglas. Kombinacija firme, role i linka mora biti jedinstvena.
Više pokušaja prijave za isti oglas agent vodi kroz zasebne prijave, ne kroz
kopiranje identičnog reda oglasa. Listove `Prijave` i `Faza N` nemoj ručno praviti
unapred; aplikacija ih može dodati prilikom potvrđenog upisa.

Ako otvaraš `.xlsx` kroz Google editor, napravi native Sheets dokument preko
**File → Save as Google Sheets**. Sama činjenica da se fajl otvara u browseru
ne znači da je pretvoren u Google Sheets. Konverzija pravi novi ID; koristi link
novog dokumenta. Server ne radi konverziju niti garantuje identičan izgled
uvezenog Excela. Proveri konverziju pre povezivanja.

Iz linka kopiraj deo između `/d/` i `/edit`:

```text
https://docs.google.com/spreadsheets/d/ID_TVOG_DOKUMENTA/edit
                                       ^^^^^^^^^^^^^^^^^^
```

ID nije naziv dokumenta, `gid` lista niti ceo URL. Dokument može biti u bilo kom
Drive folderu dostupnom izabranom nalogu; nije potreban poseban folder ili javni link.

## 5. Sačuvaj konfiguraciju tabele

Ovaj fajl pripada tvojoj instalaciji. Ne kopira se iz tuđeg naloga i ne dodaje se
u Git. Iz korena repoa pokreni blok koji čuva već postojeću konfiguraciju:

```powershell
if (-not (Test-Path .\job-status.json)) {
    Copy-Item .\job-status.example.json .\job-status.json
}
notepad .\job-status.json
```

U editoru postavi sledeće, zamenjujući `ID_TVOG_DOKUMENTA` stvarnim ID-jem:

```json
{
  "backend": "sheets",
  "spreadsheet_id": "ID_TVOG_DOKUMENTA"
}
```

Sačuvaj fajl. JSON koristi dvostruke navodnike, bez komentara i zareza posle
poslednjeg polja. Proveri da je konfiguracija čitljiva i izabrani backend tačan:

```powershell
uv run python -c "from jobtracker import config; print(config.BACKEND); print(config.SPREADSHEET_ID)"
```

**Uspeh:** prva linija je `sheets`, druga je tvoj ID. Ako izlaz ne odgovara fajlu,
proveri da nemaš stare `JOB_STATUS_BACKEND` ili `JOB_STATUS_SPREADSHEET_ID`
promenljive okruženja: one imaju prednost nad JSON-om.

<a id="google-oauth"></a>
## 6. Napravi Google OAuth klijent

### Šta je ovo i zašto je potrebno?

Repo ne sadrži zajedničke Google kredencijale. Za svoju instalaciju praviš Google
Cloud projekat i **OAuth klijent**, koji identifikuje lokalnu aplikaciju.
Preuzeti JSON opisuje taj klijent; tek odobrenje u browseru daje pristup nalogu.
Ne unosiš Google lozinku u server. Ovo je odvojeno od prijavljivanja u Codex.

Isti desktop klijent može služiti za Gmail i Sheets, ali server namerno radi
**dva odvojena odobrenja**: Gmail traži `gmail.readonly`, a Sheets `drive.file`.
Google-ov desktop Picker koristi zaseban `drive.file` tok, bez mešanja drugih
scope-ova. [Zvanično objašnjenje Picker toka](https://developers.google.com/workspace/drive/picker/guides/desktop-mobile-picker).

### 6a. Projekat i API-ji

1. Otvori [Google Cloud Console](https://console.cloud.google.com/).
2. U izboru projekata napravi **New project**, npr. `Job Application Tracker`.
3. Izaberi taj projekat. Ostani u njemu za sve naredne Google korake.
4. U **APIs & Services → Library** pronađi i uključi (**Enable**) ove API-je:

| API | Zašto ga koristi ovaj server |
| --- | --- |
| Gmail API | Čitanje poruka |
| Google Drive API | Provera odobrenog dokumenta i pravljenje test kopije |
| Google Sheets API | Čitanje tabele i potvrđeni upisi |
| Google Picker API | Izbor dokumenta tokom odobrenja |

**Uspeh:** svaki je prikazan kao uključen, odnosno ima dugme **Manage** umesto
**Enable**. API-je uključuješ u projektu budućeg OAuth klijenta.

### 6b. Ekran za odobrenje i test korisnik

1. Otvori **Google Auth Platform → Branding**, pa **Get started** ako se traži.
2. Unesi naziv aplikacije, svoj support email i kontakt email; završi kreiranje.
3. Za lični Gmail izaberi publiku **External**. Za prvi setup ostavi **Testing**.
4. U **Audience → Test users → Add users** dodaj nalog za Gmail i nalog za Sheets
   ako koristiš različite, pa sačuvaj.
5. U **Data Access → Add or Remove Scopes** dodaj:
   `https://www.googleapis.com/auth/gmail.readonly` i
   `https://www.googleapis.com/auth/drive.file`, pa sačuvaj izmene.

To registruje dozvole aplikacije; dva lokalna postupka i dalje traže različite
dozvole, odvojeno. [Google uputstvo za consent i test korisnike](https://developers.google.com/workspace/guides/configure-oauth-consent).

**Važno za ponavljanje setup-a:** kod External aplikacije u režimu Testing,
Google izdaje refresh tokene sa rokom od **7 dana** za ovakve scope-ove. Posle
isteka možeš morati ponovo da izvršiš `auth` i `sheets-auth`; čuvanje tokena to
ne može zaobići. Za dužu upotrebu prouči prelazak na Production i uslove
verifikacije svog projekta. Production i verifikacija nisu ista stvar i ne
znače da token nikada ne može isteći. [Google pravila o isteku tokena](https://developers.google.com/identity/protocols/oauth2#expiration).

### 6c. Desktop klijent i JSON

1. Otvori **Google Auth Platform → Clients → Create client**.
2. Izaberi **Application type: Desktop app**, unesi naziv i kreiraj klijent.
3. Preuzmi njegov JSON preko opcije **Download JSON** u prikazu klijenta.
4. Sačuvaj ga van repoa, npr. u svom privatnom lokalnom folderu.

Za ovaj tok ne pravimo Web application klijent, service account ili API key i
ne unosimo ručno redirect adrese. Lokalna biblioteka bira loopback port.
[Google uputstvo za desktop OAuth klijent](https://developers.google.com/workspace/guides/create-credentials#desktop-app).

U PowerShell-u zadaj **punu putanju do fajla**, uključujući `.json`:

```powershell
$env:GOOGLE_CLIENT_SECRET = Read-Host 'Nalepi punu putanju do preuzetog OAuth JSON fajla, bez okolnih navodnika'
Test-Path -LiteralPath $env:GOOGLE_CLIENT_SECRET -PathType Leaf
```

**Uspeh:** `True`. Ako je `False`, pronađi stvarni fajl i ponovi ovaj blok.
Ne unosi client ID ili vrednost client secret-a: promenljiva očekuje putanju
preuzetog fajla. U Explorer-u uključi prikaz ekstenzija ako nisi siguran u naziv.

<a id="google-odobrenje"></a>
## 7. Odobri Gmail i Sheets

Ove komande pokreći jednu po jednu, iz korena repoa i u istom terminalu u kojem
si postavio `GOOGLE_CLIENT_SECRET`. Sačekaj da se svaka završi pre naredne.
Browser i terminal treba da rade na istom računaru; ne prekidaj terminal dok
čeka Google odobrenje.

### Gmail

```powershell
uv run python -m jobtracker auth
```

Izaberi nalog čije prijave tražiš, pročitaj tražene dozvole i odobri pristup.
Ako browser nije otvoren, otvori URL koji komanda ispiše. Ako Google prikaže
upozorenje za neverifikovanu aplikaciju, proveri da je to tvoj projekat i tvoj
klijent. **Advanced → Continue/Go to app** koristi samo ako ti Google nudi tu
opciju i želiš da odobriš svoju aplikaciju. To ne rešava blokadu zbog naloga
koji nije test korisnik.

**Uspeh u terminalu:** `Authorization succeeded.`

### Google Sheets

```powershell
uv run python -m jobtracker sheets-auth
```

Izaberi nalog sa pravom izmene dokumenta, završi odobrenje i u Google Picker-u
potvrdi podešenu tabelu. Picker je namerno ograničen ID-jem i Sheets formatom:
prazan prikaz obično znači pogrešan nalog, ID ili format fajla. Ne očekuj da
vidiš ceo Drive. Ako se browser ne otvori, URL je ispisan u terminalu.
Postupak čeka do pet minuta; ako istekne, ponovi komandu.

Poruka browsera **Selection received** znači da se izbor vratio aplikaciji;
još sačekaj završnu proveru u terminalu.

**Uspeh u terminalu:**

```text
Sheets authorization succeeded. Document structure validated; no cells were changed.
```

Ako posle izbora dokumenta padne API/strukturna provera, ispravi prijavljeni
problem i ponovi `sheets-auth`. Server može iskoristiti privremeno sačuvano
odobrenje dok je važeće. Ne briši tokene ili bazu kao prvi korak rešavanja greške.

## 8. Proveri tabelu bez upisa

```powershell
uv run python -m jobtracker sheets-check
```

**Uspeh:** izlaz odgovara ovom obliku, sa tvojim ID-jem, ID-jem lista i brojem oglasa:

```text
Document validated: TVOJ_ID; job sheet ID: 123456; jobs: 12. No cells changed.
```

Broj `12` je primer. Ako dobiješ nulu, proveri redove i zaglavlja pre prve pretrage.
Ova provera ne pretražuje Gmail i ne upisuje ćelije.

Pre prvih upisa možeš proveriti ponašanje na kopiji:

```powershell
uv run python -m jobtracker sheets-verify
```

**Opciono, sa upisima:** komanda pravi novu Google kopiju i menja samo nju.
Proverava vrednosti, formatiranje, faze i ponovljenu potvrdu; ispisuje link do
kopije i ostavlja je za vizuelni pregled. Original ne služi kao test dokument.
Rezultati su u `JOB_STATUS_LOG/sheets-verification/`. Poređenje metapodataka
ne zamenjuje vizuelni pregled.

<a id="codex-povezivanje"></a>
## 9. Poveži Codex sa MCP serverom

### Šta povezujemo?

Google autorizacija je završena, ali Codex još mora da zna gde je program.
Njegov MCP klijent čita `config.toml`, pokreće lokalni Python i preko **stdio**
komunicira sa `server.py`. Ne unosiš HTTP URL i ne hostuješ server.
Kada je veza podešena, nema potrebe da u drugom terminalu ručno držiš `serve`
pokrenutim. Google odobrenje iz koraka 7 je zaseban tok; ovde ne koristiš
`codex mcp login`, koji je namenjen podržanim HTTP OAuth serverima.

Izaberi jedno mesto za registraciju:

| Opseg | Gde stavljaš zapis |
| --- | --- |
| Globalno | `%USERPROFILE%\.codex\config.toml`, podrazumevana korisnička lokacija |
| Samo projekat | `.codex/config.toml` u repou iz kojeg agent prati prijave |

Projektna registracija zahteva poverenje u projekat. Globalna ostaje dostupna i
u drugim projektima; projektni fajl je sam po sebi ne isključuje. Ako koristiš
prilagođen `CODEX_HOME`, korisnička konfiguracija je tamo.
[Zvanična OpenAI dokumentacija za MCP](https://learn.chatgpt.com/docs/extend/mcp#configure-with-configtoml)
i [pravila konfiguracionih slojeva](https://learn.chatgpt.com/docs/config-file/config-basic#configuration-precedence).

### Generiši zapis sa svojim stvarnim putanjama

Iz korena **ovog MCP repoa** izvrši sledeću komandu. Ona samo ispisuje TOML;
ne menja tvoju Codex konfiguraciju:

```powershell
uv run python -c "import json; from pathlib import Path; p=Path.cwd(); print('[mcp_servers.job-status]'); print('command = ' + json.dumps(str(p / '.venv' / 'Scripts' / 'python.exe'))); print('args = ' + json.dumps([str(p / 'server.py')]))"
```

Kopiraj ceo izlaz. Primer njegovog oblika je:

```toml
[mcp_servers.job-status]
command = 'C:\putanja\job-application-tracker-mcp\.venv\Scripts\python.exe'
args = ['C:\putanja\job-application-tracker-mcp\server.py']
```

**Ne kopiraj placeholder `C:\putanja`.** Koristi generisani izlaz. Generator
može ispisati dvostruke navodnike i `\\` u putanjama; to je validan TOML i
ne treba ga ručno „popravljati”. `command` označava Python, a `args` putanju skripte.

Za podrazumevanu globalnu lokaciju otvori fajl:

```powershell
New-Item -ItemType Directory -Force -Path "$env:USERPROFILE\.codex" | Out-Null
notepad "$env:USERPROFILE\.codex\config.toml"
```

Dodaj generisani odeljak na kraj fajla i sačuvaj. **Sačuvaj ostala podešavanja.**
Ako `[mcp_servers.job-status]` već postoji, ažuriraj njega; ne dodaj duplikat.
Za projektnu registraciju otvori odgovarajući `.codex/config.toml` umesto ovog
korisničkog fajla. Putanje i dalje vode do instalacije MCP-a, ne do agentovog repoa.

Zatvori i ponovo otvori Codex klijent da učita registraciju. U Codex CLI-ju
`/mcp` prikazuje alate; očekuje se **14 alata** iz `job-status` servera.
U drugom Codex interfejsu proveri prikaz MCP servera/alata ili sledeći poziv.

Pošalji prvi zahtev:

> Koristi job-status MCP i pozovi list_jobs sa limit=5. Prikaži firmu, rolu i
> trenutni status. Za sada nemoj pretraživati Gmail niti predlagati izmene.

**Uspeh:** vidiš rezultat poziva `list_jobs` sa oglasima iz svoje tabele i
`trace_id`. Time proveravaš stvarnu vezu sa MCP-om, ne samo tekstualni odgovor modela.

Ako želiš potvrdu svakog poziva, u isti MCP odeljak možeš dodati
`default_tools_approval_mode = "prompt"`. To je podešavanje MCP klijenta;
sam server više ne zahteva lokalnu potvrdu upisa. Posle izmene ponovo učitaj MCP vezu.

<a id="prvi-rad"></a>
## 10. Prođi prvi tok od pretrage do upisa

Za uobičajeno ažuriranje nije potrebno pokretati browser interfejs. Agent
priprema validirane predloge i primenjuje ih alatom `apply_changes` bez dodatnog
odobrenja. Ako želiš opcioni pregled ili ručnu ispravku veza, u korenu repoa pokreni:

```powershell
uv run python -m jobtracker review
```

Terminal ostaje zauzet servisom, a browser se automatski otvara sa lokalnom
adresom i pristupnim ključem. **Uspeh:** vidiš stranicu za pregled prijava na
`127.0.0.1:8765`. Koristi punu automatski otvorenu adresu sa ključem i ne deli je.
Ako se browser ne otvori, proveri podrazumevani browser i ponovo pokreni `review`.

U Codex-u zadaj zahtev, zamenjujući naziv stvarnom firmom iz svoje tabele:

> Koristi job-status MCP da proveriš prijave za firmu „NAZIV IZ TABELE”. Najpre
> pogledaj zaglavlja kandidata, pročitaj relevantne poruke, razdvoji pokušaje
> prijave i ažuriraj statuse, faze i datume uz izvore. Pretpostavke jasno zabeleži.

Očekivani tok je: `list_jobs` → `search_jobs` → čitanje odabranih kandidata →
razvrstavanje prijava → `propose_excel_changes` → `apply_changes` →
`complete_job_analysis`. `propose_excel_changes` važi za oba backenda. Prosledi dobijeni
`run_id` narednim alatima da bi koristili isti katalog i kontekst grupe.
Ne očekuj da svaki oglas ima pronađenu prepisku.

`apply_changes` grupiše do 50 oglasa i 1 MiB zahteva po atomskom upisu. Konfliktni
oglasi se preskaču, a nezavisne izmene nastavljaju. Ne menjaj iste redove u
Sheets-u tokom upisa: lokalni lock ne zaključava Google interfejs.
Zaustavi opcioni lokalni pregled sa `Ctrl+C` kada završiš.

Čitanje nije završena analiza. `complete_job_analysis` čuva odluku, pa naredni
tok vraća samo neobrađene poruke i nezavršene slučajeve. Gmail upiti i dalje
proveravaju istoriju, ali već poznata zaglavlja i tela koriste lokalni keš.
Status može ostati isti, ali poznati datum prijave, datum faze, novi izvori i
napomene ipak moraju biti upisani. Za relevantne poruke završetak zahteva
`facts_json` sa podacima koji odgovaraju sačuvanim redovima. Nepoznat datum ostaje
prazan uz obrazloženje u napomeni. Nerelevantne poruke označavaju se posebno,
uz razlog. Predlog sam po sebi ne završava posao: prvo se primenjuje i proverava.
Za obnovu iz prethodno sačuvanih podataka koristi `search_jobs(mode="cached")`
i `read_candidate_messages(cache_only=true)`; oba rade bez Gmail poziva.
Stare oznake „završeno” bez provere upisa ne skrivaju poruke u novom toku.
`mode="reconcile"` omogućava ponovnu analizu. Pravilo „odbijeno nakon 30 dana”
ne primenjuje se bez izričitog zahteva u konkretnom ažuriranju.
[Argumenti i rezultati svih alata](docs/tools.md).

## Šta radiš sledeći put?

Ne kloniraš repo ponovo i ne praviš novi OAuth klijent. Codex koristi sačuvanu
registraciju, a server sačuvane tokene dok važe. Za razgovor o prijavama otvori
Codex u odgovarajućem projektu i zadaj zahtev. `review` je opcioni pregled.
Ako Google opozove ili istekne odobrenje, ponovi odgovarajući `auth`
postupak sa putanjom OAuth JSON-a. `$env:` vrednosti nisu trajno podešavanje i
mogu nedostajati u novom terminalu; validnim tokenima JSON nije potreban pri
svakom pozivu alata.

Za trajno usmeravanje agenta možeš u njegov `AGENTS.md` upisati da za praćenje
prijava koristi `job-status` MCP. To usmerava izbor alata; ne menja pristupne dozvole.

<a id="greske"></a>
## Ako nešto ne radi

| Simptom | Provera i sledeći korak |
| --- | --- |
| `uv` ili `git` nije prepoznat | Proveri instalaciju i otvori nov terminal; za repo možeš koristiti ZIP. |
| `No pyproject.toml` ili `No module named jobtracker` | Vrati terminal u koren MCP repoa i koristi `uv run ...`. |
| `uv sync --locked` prijavi neusaglašen lock | Proveri da su `pyproject.toml` i `uv.lock` iz iste verzije repoa; ne briši lock kao prvi korak. |
| `FileNotFoundError` za OAuth JSON | Putanja mora voditi do stvarnog fajla sa ekstenzijom `.json`; `Test-Path -LiteralPath $env:GOOGLE_CLIENT_SECRET -PathType Leaf` treba da vrati `True`. |
| `403 access_denied`, aplikacija se testira | Dodaj baš nalog iz browsera u **Audience → Test users**, sačuvaj i ponovi autorizaciju. |
| Google prijavi zabranu administratora | Nalog/organizacija ima svoja pravila; obrati se administratoru, ne menjaj nasumično scope-ove. |
| Picker je prazan | Proveri nalog, edit pristup, ID iz JSON-a i da dokument nije `.xlsx`; folder nije kriterijum. |
| `SERVICE_DISABLED` / `accessNotConfigured` | Uključi navedeni API u projektu preuzetog OAuth klijenta, pa ponovi `sheets-auth`. |
| Neodgovarajuća zaglavlja / više listova oglasa | Proveri prve četiri kolone i nazovi ciljni list `jobs`; za ponovni setup ostavi isti dokument. |
| `invalid_grant`, opozvano ili isteklo odobrenje | Ponovi odgovarajući auth; imaj u vidu sedmodnevni rok u Testing režimu. Ne briši bazu prijava. |
| Codex nema `job-status` alate | Proveri TOML lokaciju, dupliran odeljak i putanje; restartuj klijent. Za projektnu konfiguraciju proveri poverenje u projekat. |
| MCP ne može da pokrene Python | Proveri generisane putanje i `.venv`; posle premeštanja repoa uradi `uv sync --locked` i ponovo generiši konfiguraciju. |
| `serve` stoji bez poruke | To je stdio server koji čeka MCP zahteve. Za ručno pokrenut test prekini sa `Ctrl+C`; Codex ga inače pokreće sam. |
| Lokalna stranica odbija pristup | Otvori aktuelnu adresu sa ključem koju je pokrenuo `review`; stari bookmark posle restarta ima stari ključ. |
| Port 8765 je zauzet | Proveri da `review` već ne radi. Po potrebi u njegovom terminalu postavi `$env:JOB_STATUS_REVIEW_PORT = '8766'` i ponovi `review`. |
| Predlog odbijen zbog promene dokumenta | Ponovo pročitaj stanje i napravi novi predlog. Kod neizvesnog upisa prvo proveri stvarne ćelije. |

## Gde su lokalni podaci?

Na Windows-u podrazumevano su u `%LOCALAPPDATA%\job-status-mcp\`:
`auth/` sadrži OAuth tokene, a direktorijum prema identitetu izvora bazu, backup-e
i `logs/`. Staro ime direktorijuma namerno čuva kompatibilnost. Repo sadrži
lokalni ignorisani `job-status.json`, a ne lične tokene i mejlove. Detaljne
putanje i override promenljive su u [docs/setup.md](docs/setup.md).

Ne dodaj OAuth JSON, tokene, lični Excel ili audit u Git. `.gitignore` ne šifruje
podatke niti sprečava OneDrive/drugu sinhronizaciju. Izmena putanje tabele ili ID-ja
može izabrati novu bazu; ne očekuj automatski prenos prethodne istorije.

<a id="excel-varijanta"></a>
## Excel varijanta

Gmail i agent rade isto, a umesto Sheets-a tabela ostaje lokalni `.xlsx` fajl.
Google Drive, Sheets i Picker koraci tada nisu potrebni.

1. Uradi korake 1–3. Pripremi Excel čiji prvi list ima prva četiri zaglavlja iz
   koraka 4: `Firma`, `Naslov oglasa ili rola`, `Direktan link`, `Status`.
2. U `job-status.json` ostavi `"backend": "xlsx"` i `"spreadsheet_id": ""`.
3. Pripremi Google projekat, **samo Gmail API**, consent/test korisnika i Desktop
   OAuth klijent iz koraka 6. Potreban scope je samo `gmail.readonly`.
4. Izvrši `auth` iz koraka 7; preskoči `sheets-auth`, `sheets-check` i `sheets-verify`.
5. Registruj MCP kao u koraku 9, ali njegovom TOML odeljku dodaj punu putanju Excela:

```toml
[mcp_servers.job-status.env]
JOB_STATUS_WORKBOOK = 'C:\podaci\prijave.xlsx'
```

U terminalu u kojem pokrećeš `review` takođe postavi istu putanju:

```powershell
$env:JOB_STATUS_WORKBOOK = 'C:\podaci\prijave.xlsx'
uv run python -m jobtracker review
```

Primer putanje zameni svojom. Bez podešavanja traži se `1- Job search.xlsx` iz
radnog direktorijuma procesa, što može biti drugi folder od MCP repoa. Zbog toga
koristi apsolutnu putanju. Nemoj držati Excel fajl otvorenim u aplikaciji koja
blokira upis dok potvrđuješ promenu. Napredni Excel objekti mogu biti izmenjeni
bibliotekom `openpyxl`; `.xlsm` nije podržan.

<a id="druga-okruzenja"></a>
## Druga okruženja

Na macOS/Linux-u instaliraj `uv` prema zvaničnom uputstvu iz koraka 1. `uv sync`
i `uv run python -m jobtracker ...` ostaju isti. Umesto PowerShell `$env:...`
koristi `export GOOGLE_CLIENT_SECRET='/putanja/client_secret.json'`; lokalni
JSON kopiraj sa `cp`, bez prepisivanja postojeće konfiguracije. Python izvršni
fajl je `.venv/bin/python`, a ne `.venv/Scripts/python.exe`. Za MCP koristi
apsolutne putanje do tog Python-a i `server.py`.

Drugi MCP klijent takođe mora podržavati lokalni **stdio** server: kao komandu
zadaj projektni Python, a kao argument apsolutnu putanju `server.py`. Google
setup ostaje isti. Udaljeni/cloud agent ne može sam pristupiti putanji i tokenima
na tvom računaru bez odgovarajuće veze sa lokalnim okruženjem.

## Struktura i razvoj

```text
jobtracker/              Implementacija servera, integracija i lokalnog pregleda
  mcp_server.py          MCP alati i instrukcije agentu
  __main__.py            Auth, serve, check i review komande
server.py                Launcher za postojeće MCP konfiguracije
tests/                   Testovi sa generisanim podacima i lažnim API-jima
docs/                    Konfiguracija, ugovor alata i arhitektura
job-status.example.json  Primer lokalne konfiguracije
pyproject.toml           Python zahtevi i zavisnosti
uv.lock                  Zaključane verzije zavisnosti
```

Lokalni testovi ne zahtevaju odobren pristup ličnom Google nalogu:

```powershell
uv run python -m unittest discover -s tests -v
```

Za opcione žive Sheets provere koristi eksplicitno `sheets-verify` iz koraka 8.
Nema automatskog workera za periodično ažuriranje statusa.

- [Sve konfiguracione promenljive i detalji setup-a](docs/setup.md)
- [MCP alati, argumenti, odgovori i tracing](docs/tools.md)
- [Arhitektura, bezbednosne granice i oporavak upisa](docs/architecture.md)
