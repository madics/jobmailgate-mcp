# Setup i konfiguracija

## Podešavanja

Server čita `job-status.json` iz korena implementacije. Promenljive okruženja
imaju prednost. Počnite od `job-status.example.json`, bez prepisivanja već
podešenog lokalnog fajla.

| Promenljiva | Namena |
| --- | --- |
| `JOB_STATUS_BACKEND` | `sheets` ili `xlsx`; inače lokalni `backend`, pa `xlsx` |
| `JOB_STATUS_SPREADSHEET_ID` | Jedini dozvoljeni Sheets dokument; inače lokalni `spreadsheet_id` |
| `JOB_STATUS_WORKBOOK` | Apsolutna putanja do Excela; inače `1- Job search.xlsx` iz radnog direktorijuma |
| `JOB_STATUS_STATE` | Baza, veze, snimci i write journal; inače direktorijum prema identitetu izvora |
| `JOB_STATUS_AUTH` | Direktorijum OAuth tokena, nezavisan od izvora oglasa |
| `JOB_STATUS_LOG` | Audit i integracioni izveštaji; inače `JOB_STATUS_STATE/logs` |
| `JOB_STATUS_START_DATE` | Početak Gmail pretrage, `YYYY-MM-DD`; inače cela istorija |
| `GOOGLE_CLIENT_SECRET` | Putanja do OAuth client JSON-a za Gmail i Sheets fallback |
| `GOOGLE_SHEETS_CLIENT_SECRET` | Opcioni zaseban OAuth client JSON za Sheets |

Na Windows-u podaci su pod `%LOCALAPPDATA%/job-status-mcp/`. Bez `LOCALAPPDATA`
koristi se `~/job-status-mcp/`. Staro ime direktorijuma zadržava postojeće
odobrenje i istoriju. Tokeni su u `auth/`; stanje je odvojeno prema hash-u ID-ja
Sheets dokumenta ili putanje Excel fajla. Eksplicitni `JOB_STATUS_STATE` može
nadjačati podelu, ali ne koristite staru Excel bazu za novi Sheets dokument.

MCP server i review interfejs moraju koristiti ista podešavanja. Promenljive
postavljene u jednom terminalu ne prenose se drugim već pokrenutim procesima.
Po potrebi podesite ih u konfiguraciji MCP klijenta.

Ranije verzije su pisale logove u `.job-status/` u repou. Pri nadogradnji
sačuvajte ih izvan repoa; podrazumevano mesto novih logova sada je
`JOB_STATUS_STATE/logs`. Autorizacije i baze ostaju na prethodnim lokacijama.

## Google autorizacija

1. Napravite Google Cloud projekat i OAuth klijent tipa **Desktop app**.
2. Uključite Gmail API; za Sheets i Drive API, Sheets API i Picker API.
3. U test režimu dodajte nalog u **Audience → Test users**.
4. Zadajte putanju preuzetog JSON-a i izvršite `auth`, a za Sheets i
   `sheets-auth`, kao u [README-u](../README.md).

Bez postavljene putanje klijenta koristi se `credentials.json` iz direktorijuma
za autorizaciju. Gmail čuva `token.json`, a Sheets odvojeni `sheets-token.json`.
Korisnik završava Google odobrenje u browseru; MCP pozivi ne pokreću OAuth.

Sheets koristi samo `drive.file`. Izbor mora odgovarati podešenom ID-ju.
Potreban je native Google Sheets dokument sa pravom izmene. Setup proverava
strukturu bez upisa, pamti numerički ID lista i aktivira token tek posle provere.
Ako API ili struktura nisu spremni, privremeni `sheets-pending-<id>.json`
omogućava nastavak komandom `sheets-auth` dok je odobrenje važeće.

## Struktura tabele

Sheets mora imati list sa zaglavljima za firmu, rolu, link i status. Podržani su,
između ostalih, `Firma`, `Pozicija`, `Oglas`, `Status`, kao i Excel nazivi ispod.
Validan `jobs` list ima prednost; ako ga nema i više listova odgovara, setup
zahteva razrešenje. Pamti se numerički ID, pa promena naziva ne preusmerava upise.

Za Excel izaberite `backend: xlsx` i u okruženju servera postavite:

```powershell
$env:JOB_STATUS_WORKBOOK = 'C:\podaci\prijave.xlsx'
```

Prvi list počinje kolonama `Firma`, `Naslov oglasa ili rola`, `Direktan link`,
`Status`. Jedan red predstavlja oglas; firma, rola i link zajedno su jedinstveni.
Sheets autorizacija nije potrebna za Excel.

Istorija ide u `Prijave`, a faze u `Faza 1`, `Faza 2`, itd. Odbijanje je status,
ne faza. Faza 1 je prvi korak selekcije nakon evidentirane prijave; različiti
pokušaji prijave imaju zasebne ID-jeve.

## Rešavanje grešaka

- **403 access_denied / test aplikacija:** proverite test korisnika i nalog.
- **API nije uključen:** uključite API u projektu OAuth klijenta i ponovite proveru.
- **Prazan Picker:** proverite nalog, podešeni ID i native Sheets format.
  Dokument drugog naloga podelite autorizovanom nalogu kao Editor.
- **Kopija ili konverzija dokumenta:** dobija novi ID i novo lokalno stanje;
  promenite konfiguraciju i ponovite autorizaciju.
- **Opozvan token:** ponovite `auth` ili `sheets-auth`.
- **Konflikt predloga:** napravite novi predlog prema trenutnom stanju.
- **Neizvestan upis:** prvo proverite stvarne ćelije. Lokalni interfejs može
  arhivirati provereni pokušaj bez ponavljanja ili poništavanja upisa.

`sheets-verify` pravi zasebnu test kopiju, proverava upise i ostavlja kopiju.
Rezultati su u `JOB_STATUS_LOG/sheets-verification/`. Poređenje metapodataka
ne zamenjuje vizuelni pregled u Google Sheets-u.
