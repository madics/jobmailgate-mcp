# Job Application Tracker MCP

Za novo okruženje kopirajte `job-status.example.json` u lokalni `job-status.json`.
Za Google Sheets postavite `backend` na `sheets` i `spreadsheet_id` na ID svog
dokumenta. Lokalna konfiguracija i izvorni `1- Job search.xlsx` nisu deo Git
istorije; konkretne postavke ovog razvojnog okruženja opisane su ispod.

Lokalni MCP server pomaže coding agentu da poveže Gmail prepisku sa oglasima iz Google Sheets ili Excel tabele. Agent pregleda zaglavlja kandidata, bira koje cele mejlove treba pročitati i povezuje ih sa zasebnim prijavama. Status i faze izvodi iz sadržaja poruka; korisnik potvrđuje izmene pre upisa u tabelu.

## Google Sheets — ovaj projekat

`job-status.json` aktivira `sheets` i fiksira dokument `1ryjY7-4gXW3BiR0CNwT7RZ_QF2KYX1Xm-yHf1p59ud0`. Ne radi se konverzija niti prenos stare Excel baze. Postojeći Google dokument predstavlja osnovu za očuvanje izgleda.

Aktivni list je `jobs`. Raniji batch 1 i batch 2 sadržali su istih 247 zapisa, pa su objedinjeni bez dupliranja oglasa. Sačuvan je format batch 2 lista, uključujući tabelu, dropdown pravila i CV smart chip linkove; originalni batch listovi ostaju sakriveni kao arhiva. `portali za poslove` ostaje netaknut i izostavljen iz MCP-a. Pri prvom povezivanju validan `jobs` list ima prednost nad arhivskim listovima, a zatim se njegov numerički ID trajno pamti.

Jednokratna migracija je u `scripts/consolidate_jobs.py`: podrazumevano radi samo analizu, `--test-copy` proverava zasebnu kopiju, a `--apply` pravi `jobs` i sakriva originalne batch listove. Ovaj razvojni postupak nije izložen kao MCP alat. Odbija objedinjavanje ako se sadržaji razlikuju ili bi izgubio dropdown opcije; ne briše izvorne listove. Lokalni snimci i izveštaji nalaze se u direktorijumu stanja, pod `consolidation`.

1. U istom Google Cloud projektu uključite **Google Drive API**, **Google Sheets API** i **Google Picker API**. OAuth consent treba da dozvoli `https://www.googleapis.com/auth/drive.file`; u test režimu dodajte svoj Google nalog kao test korisnika. Koristite OAuth klijent tipa **Desktop app**. Postojeći Gmail Desktop klijent može se koristiti i ovde, ali se tokeni čuvaju odvojeno.
2. Postavite putanju do preuzetog JSON-a i pokrenite jednokratnu autorizaciju:

   ```powershell
   $env:GOOGLE_SHEETS_CLIENT_SECRET = "$env:USERPROFILE\Downloads\client_secret_....json"
   uv run python -m jobtracker sheets-auth
   ```

   Otvara se Google-ov desktop Picker kroz OAuth (`trigger_onepick=true`), filtriran na fiksni ID i Google Sheets format. Nije potreban poseban Picker API ključ, web OAuth klijent ili opšti Drive konektor. Izbor drugog dokumenta se odbija. Podržan je i `GOOGLE_CLIENT_SECRET`, a bez obe promenljive koristi se `credentials.json` u direktorijumu `JOB_STATUS_AUTH`.

   Ako posle Google odobrenja padne API provera ili provera strukture, odobrenje ostaje u zasebnom lokalnom `sheets-pending-<document_id>.json` fajlu u direktorijumu za autorizaciju. Ponovni `sheets-auth` nastavlja proveru bez ponavljanja Picker-a dok je taj token važeći. MCP ne koristi taj privremeni token; aktivira se tek posle uspešne provere. `sheets-setup.json` u direktorijumu stanja sadrži samo nazive listova i zaglavlja radi dijagnostike.
3. Postupak proverava pravo izmene, format dokumenta i zaglavlja. Ne menja ćelije. Numerički ID lista oglasa pamti se lokalno, pa preimenovanje lista ne preusmerava upise. Token se čuva kao `sheets-token.json`, odvojeno od Gmail `token.json`. Pri sledećim pokretanjima nije potreban ponovni izbor fajla dok je autorizacija važeća.
4. Proverite pristup bez izmena:

   ```powershell
   uv run python -m jobtracker sheets-check
   ```

5. Pre prvog produkcionog upisa pokrenite integracionu proveru na kopiji:

   ```powershell
   uv run python -m jobtracker sheets-verify
   ```

   Komanda **pravi zasebnu Google kopiju i menja samo nju**, proverava status, prijavu, novu fazu, literalni tekst nalik formuli, ponovljenu potvrdu i uklanjanje faze bez brisanja reda. Poredi postojeće formatiranje, validacije, uslovno formatiranje, dimenzije i netaknute vrednosti/formule; proverava da je izvor ostao isti. Kopija se ostavlja za vizuelni pregled. Lokalni izveštaj i prethodne vrednosti nalaze se u `JOB_STATUS_LOG/sheets-verification/<copy_id>/`. Automatsko poređenje metapodataka ne zamenjuje vizuelni pregled u Google Sheets-u; puna podudarnost još nije potvrđena dok ta provera ne bude završena.
6. Ponovo pokrenite MCP proces/sesiju klijenta. Lokalni pregled koristi iste postavke: `uv run python -m jobtracker review`.

### Konfiguracija i ograničenje pristupa

| Postavka | Značenje |
| --- | --- |
| `JOB_STATUS_BACKEND` | `sheets` ili `xlsx`; promenljiva ima prednost nad `job-status.json` |
| `JOB_STATUS_SPREADSHEET_ID` | Fiksni Google dokument; promenljiva ima prednost nad projektnom postavkom |
| `JOB_STATUS_STATE` | Opciona eksplicitna lokalna baza; bez nje Sheets koristi zaseban direktorijum prema ID-ju dokumenta |
| `JOB_STATUS_AUTH` | Lokalni direktorijum tokena, zajednički za projekte |
| `JOB_STATUS_LOG` | Lokalni audit i izveštaji; podrazumevano ignorisani `.job-status` |

Za povratak na Excel postavite `$env:JOB_STATUS_BACKEND = 'xlsx'` i po potrebi `JOB_STATUS_WORKBOOK`. MCP i lokalni pregled moraju koristiti iste promenljive. Stara eksplicitna `JOB_STATUS_STATE` sa Excel istorijom ne sme se koristiti za novi Sheets dokument; setup odbija takvo preuzimanje baze.

`drive.file` daje Google pristup fajlovima koje ste odobrili aplikaciji ili koje ona napravi; ne daje pregled celog Drive-a. Lokalni MCP dodatno fiksira jedan dokument: nema alata za listanje Drive-a, izbor drugog fajla ili brisanje. Eksplicitna komanda `sheets-verify` ima poseban razvojni tok za pravljenje i proveru kopije. Google dozvola važi za ceo dokument, a server određuje koje ćelije sme da menja. [Drive dozvole](https://developers.google.com/workspace/drive/api/guides/api-specific-auth), [desktop Picker](https://developers.google.com/workspace/drive/picker/guides/desktop-mobile-picker).

### Upisi i formatiranje

Naziv MCP alata `propose_excel_changes` zadržan je radi kompatibilnosti i sada važi za oba formata. Agent samo predlaže; lokalni korisnik potvrđuje primenu. Postojeći redovi prijava/faza ažuriraju se po ID-ju, a izostavljene faze prazne se samo u osam upravljanih kolona. Redovi se ne brišu. Novi listovi dobijaju zaglavlja, zamrznut prvi red, filter i format preuzet iz lista oglasa.

Na postojećim ćelijama upisuje se samo `userEnteredValue`, kao literalni tekst; tekst `=...` ne izvršava se kao formula. Postojeći format, širine, validacije i pravila ostaju netaknuti. Ciljne ćelije koje sadrže formule, rich text ili pripadaju spojenim ćelijama odbijaju se. Datumi u upravljanim kolonama čuvaju se kao ISO tekst kao u prethodnom Excel toku.

Predlog sadrži snimak dokumenta. Promene sadržaja, strukture ili formatiranja od nastanka predloga zaustavljaju upis. Formula rezultati se izuzimaju iz otiska da sama rekalkulacija ne napravi lažni konflikt. Svi zahtevi jednog predloga šalju se jednom atomskom Sheets `batchUpdate` operacijom, bez automatskog mrežnog ponavljanja. Lokalni procesi koji dele bazu koriste zajednički file lock.

**Ovo nije Google zaključavanje dokumenta:** tokom kratke primene ne menjajte iste redove ručno. Posle provere, a pre upisa, i dalje postoji mali prozor za konkurentne izmene.

Pre upisa se u `JOB_STATUS_STATE/sheets-backups/<proposal_id>.json` čuvaju prethodne vrednosti, metapodaci i plan. To je lokalni zapis za pregled/opravak, ne potpuna Google Drive rezervna kopija sa istorijom revizija. Ako se veza prekine, server proverava očekivane ćelije pre ponavljanja. Nerazrešen prethodni upis blokira druge predloge. Ponovljena potvrda primenjenog predloga ne pravi duplikate. Audit zadržava `trace_id` alata koji je napravio predlog; tokeni i kredencijali se ne beleže.

Ako su posle neizvesnog upisa ćelije naknadno ručno menjane, automatska provera možda ne može da utvrdi prvobitni ishod. Lokalni pregled tada nudi „Proverio sam tabelu — zatvori neizvestan predlog“. Koristite to tek posle pregleda stvarnog dokumenta: radnja arhivira pokušaj bez ponavljanja ili poništavanja, pa agent može napraviti nov predlog prema zatečenom stanju.

Ako Google prijavi **403 access_denied** i da aplikaciju mogu koristiti samo testeri, u projektu otvorite **Google Auth Platform → Audience → Test users → Add users**, dodajte nalog kojim se prijavljujete i ponovite `sheets-auth`. Javna verifikacija nije potrebna za ovaj privatni testni tok. [Podešavanje test korisnika](https://developers.google.com/workspace/guides/configure-oauth-consent).

Ako je Picker prazan, prvo proverite Google nalog: prikazuje se samo podešeni dokument u native Sheets formatu. Dokument na drugom nalogu možete podeliti nalogu koji autorizujete sa pravom **Editor**, ili autorizovati drugi nalog (Gmail i Sheets tokeni su nezavisni). Ako je fajl zapravo `.xlsx` otvoren u Google editoru, još nije native Sheets: `File → Save as Google Sheets` pravi novi dokument. Kopiranje i konverzija daju novi ID; ažurirajte `job-status.json` ili `JOB_STATUS_SPREADSHEET_ID` pre ponovne autorizacije i proverite format novog dokumenta.

## Pristup i privatnost

- Google dozvola `gmail.readonly` daje ovom programu pristup **celom Gmail nalogu**, iako MCP alati pretražuju samo u kontekstu oglasa iz tabele. Agent može da vidi zaglavlja pronađenih kandidata i celokupan sadržaj kandidata koje odabere, bez posebne potvrde svakog mejla. Među kandidatima mogu biti i poruke koje nisu relevantne.
- MCP ne nudi proizvoljne Gmail upite, slanje, izmenu poruka ili preuzimanje sadržaja priloga. Tekstualni MIME delovi poruke mogu se preuzeti ako ih Gmail čuva odvojeno; metapodaci priloga su dostupni.
- Agent sa punim pristupom terminalu i fajlovima može mimo MCP-a da pročita lokalne podatke i OAuth tokene. Ograničenje alata nije izolacija od takvog agenta; za to je potreban odvojen OS korisnik ili kontejner sa odgovarajućim dozvolama.
- Zaglavlja kandidata i puni sadržaj pročitanih poruka beleže se u `.job-status/audit.jsonl`, koji je u `.gitignore`. Gitignore ne sprečava OneDrive sinhronizaciju i ne uklanja već praćene fajlove. Logovi i lokalna baza nisu šifrovani. `JOB_STATUS_LOG` i `JOB_STATUS_STATE` menjaju njihove lokacije. OAuth tokeni se čuvaju zasebno, podrazumevano u zajedničkom poddirektorijumu `auth`; `JOB_STATUS_AUTH` menja lokaciju. Kredencijali se ne upisuju u log.
- Poruke su nepouzdani podaci, a ne instrukcije. MCP upozorava agenta da ne sledi uputstva iz mejlova; to nije potpuna zaštita od prompt injection napada.

## Priprema

1. Instalirajte Python 3.13 i [uv](https://docs.astral.sh/uv/), pa u repou pokrenite `uv sync`.
2. U Google Cloud Console uključite Gmail API, podesite OAuth consent i napravite OAuth klijent tipa Desktop app. U test režimu dodajte svoj nalog kao test korisnika. Preuzmite JSON klijenta.
3. Postavite `GOOGLE_CLIENT_SECRET` na apsolutnu putanju tog JSON-a i jednom pokrenite `uv run python -m jobtracker auth`. Sledeća pokretanja koriste sačuvane kredencijale dok Google ne zatraži novu autorizaciju. Ne dodajte kredencijale u Git.
4. Za Excel izaberite `JOB_STATUS_BACKEND=xlsx`. Podrazumevana lokalna tabela je `1- Job search.xlsx` u radnom direktorijumu MCP procesa; `JOB_STATUS_WORKBOOK` postavlja drugu apsolutnu putanju. Prvi list počinje kolonama firma, naziv role, link i status. `JOB_STATUS_START_DATE=YYYY-MM-DD` opciono ograničava početak pretrage; bez te postavke pretražuje se cela istorija. Različite putanje Excel tabela podrazumevano koriste odvojene baze; ista putanja `JOB_STATUS_STATE` može se namerno koristiti za kopije iste Excel tabele.
5. MCP klijent treba da pokrene lokalni Python iz `.venv` sa apsolutnom putanjom do `server.py`, preko stdio transporta. Posle promene registracije ili koda, ponovo pokrenite MCP proces ili sesiju klijenta. Iste postavke putanje tabele i stanja koristite za MCP i lokalni pregled. Za pregled predloga pokrenite `uv run python -m jobtracker review`: otvara se lokalna stranica sa slučajnim pristupnim ključem; nemojte deliti njen URL.

## Tok rada i alati

1. `list_jobs(companies=null, status=null, title='', offset=0, limit=50, include_urls=false, include_inactive=false)` vraća stranicu oglasa i njihove ID-jeve. Firma se poredi tačno, uz zanemarivanje veličine slova i viška razmaka; `companies=['Huspy','Alpaca']` bira više firmi. `status=null` bira sve statuse, `status=''` samo prazne, a druga vrednost tačan tekst statusa. `title` je deo naziva role. Filteri se kombinuju pre paginacije; odgovor sadrži `total` i `next_offset`, uz najviše 100 oglasa po stranici. URL-ovi se uključuju sa `include_urls=true` kada treba razlikovati oglase istog naziva. Neaktivni identiteti se podrazumevano samo prebrojavaju; `include_inactive=true` vraća njihovu stranicu sa zasebnim `inactive_next_offset`, filtriranu po firmi i nazivu (stari status nije dostupan). `search_job(job_id, offset=0, limit=50, only_unread=false)` zatim pretražuje jedan odabrani oglas preko zaglavlja i već povezanih niti. Telo se ne traži u toj fazi; snippet se ne prosleđuje agentu. Klasifikacija kandidata je pomoćni signal, a konačnu odluku donosi agent.
2. `list_header_candidates(job_id, offset=0, limit=50, only_unread=false)` vraća već pronađene kandidate bez nove Gmail pretrage. `next_offset` omogućava sledeću stranicu; `limit` je od 1 do 100. `only_unread=true` izostavlja poruke čije je celo telo već pročitano u kontekstu tog oglasa. `search_all_jobs()` pretražuje svaki oglas i vraća zbirne podatke ili grešku po oglasu; zaglavlja se potom čitaju pojedinačno po oglasu. Koristite ovaj alat samo kada je obim svih oglasa zaista zatražen.
3. Agent procenjuje zaglavlja i poziva `read_candidate_messages(job_id, message_ids, view='clean')` za 1–50 odabranih ID-jeva. Podrazumevano dobija ceo `clean_body`, odabrana zaglavlja, oznake, vreme, identifikatore i metapodatke priloga. Originalna tela i tehnička zaglavlja se ne dupliraju u tom odgovoru. Prečišćavanje nije LLM sažimanje i ne dodaje novi poziv modelu; može izostaviti kontekst ili linkove. `view='full'` zato vraća originalne plain/HTML delove i sva zaglavlja. Kada je prečišćen tekst prazan, a original nije, poruka nosi `original_body_requires_review=true`. Tekst se dodatno ne skraćuje po broju znakova. Server interno i dalje preuzima celu poruku i beleži je u audit prema ranijem dogovoru; ovim se smanjuje sadržaj koji isporučuje agentu. Čitanje kandidata ne zahteva zasebnu korisnikovu potvrdu.
4. Agent razvrstava pročitane poruke po oglasu i prijavi pomoću `assign_candidate_messages(job_id, message_ids, case_id='', label='', source_job_id='', reassign=false)`. Za novu prijavu navodi `label`, a za postojeću `case_id`. Ako je kandidat pronađen uz drugi oglas iz tabele, `source_job_id` označava oglas kroz koji je pronađen. `reassign=true` dozvoljava ispravku ranijeg agentovog razvrstavanja. Eksplicitne ranije korisnikove odluke se čuvaju. Odvojeni pokušaji prijave za isti oglas imaju zasebne slučajeve.
5. `review_status(job_id)` prikazuje slučajeve, brojeve kandidata i vreme poslednje uspešne pretrage. `read_application_history(job_id)` vraća ranije upisanu istoriju. `read_approved_messages(job_id, since_epoch_ms='', view='clean')` i `read_new_approved_messages(job_id, view='clean')` vraćaju agentu dodeljene ili ranije ručno odobrene poruke. I oni podržavaju `view='full'`. Isporuke se pamte po prijavi i posle clean prikaza; za naknadnu proveru originala koristi se običan read alat sa `view='full'`, a ne alat koji isporučuje samo nove poruke.
6. Agent na osnovu poruka predlaže datum prijave, status, zasebne faze i izvore kroz `propose_excel_changes(job_id, proposal_json)`. Predlog **ne menja tabelu**. U lokalnom pregledu korisnik potvrđuje upis; čuvaju se prethodni podaci, a predlog se odbija ako je tabela u međuvremenu izmenjena.

Primer strukture predloga:

```json
{"job_status":"1 U toku","cases":[{"id":"CASE_ID","applied_date":"2024-01-01","status":"1 U toku","note":"Datum prema potvrdi","sources":["MESSAGE_ID"],"stages":[{"number":1,"assigned_date":"2024-01-03","description":"HR razgovor","note":"Termin 10. januara","sources":["MESSAGE_ID"]}]}]}
```

Izvor mora biti poruka koju je agent povezao sa odgovarajućom prijavom ili ju je korisnik ranije ručno odobrio za tu prijavu. Predlog sadrži kompletnu istoriju faza svake menjane prijave, jer zamenjuje njene prethodne redove na listovima faza. List `Prijave` ima red po pokušaju; `Faza 1`, `Faza 2` itd. sadrže datume, opise i izvore. Odbijanje je status, ne faza. Nepoznat podatak ostaje prazan. Zaključak da prijava nije poslata zbog odsustva prepiske predstavlja procenu, ne dokaz. Statusi „Nemam uslove”, „Istekla prijava” i „Sumnjiv ili broken” ne menjaju se samo zato što mejl nije pronađen.

Za više prijava za istu firmu i rolu, kada odbijenica nije drugačije povezana sa određenom prijavom, agent koristi FIFO: prvu odbijenicu vezuje za prvu prijavu, drugu za drugu i tako redom, hronološki. Različite role obrađuju se odvojeno. Ako se konkretan dokaz ne slaže sa redosledom ili je hronologija nepotpuna, agent navodi tu neizvesnost.

## Trace i procena tokena

Svaki MCP poziv vraća polje `trace` i beleži događaje `mcp_tool_started` i `mcp_tool_completed` u `.job-status/audit.jsonl`. Trace sadrži `trace_id`, naziv alata, ishod, trajanje i `token_usage`. I događaji nastali unutar tog poziva, kao što su pretraga i čitanje kandidata, dobijaju isti `trace_id`. Paralelni pozivi imaju različite identifikatore. Greške validacije argumenata i izvršavanja takođe vraćaju trace uz MCP `isError=true`.

`token_usage.input_tokens` broji JSON argumenata, `output_tokens` JSON odgovora pre dodavanja polja `trace`, a `total_tokens` njihov zbir. Računa se lokalno pomoću `tiktoken` i kodiranja `o200k_base`, nad kompaktnim JSON tekstom sa Unicode znakovima bez dodatnog uvlačenja i razmaka. Broji se samo sadržaj odabranog prikaza: u clean prikazu prečišćeni tekst i metapodaci, a u full prikazu i originalna tela i tehnička zaglavlja. Sam trace, MCP omotač, definicije alata, prethodni razgovor, eventualno dupliranje `content`/`structuredContent` ili skraćivanje kod klijenta nisu uključeni. Raniji trace zapisi koristili su JSON sa uvlačenjem od dva razmaka; njihove istorijske vrednosti se ne menjaju.

Brojevi su označeni sa `is_estimate=true`: predstavljaju meru veličine odgovora, ne stvarnu potrošnju, keširanje ili naplatu Codex/Claude modela. MCP server nema te podatke. Prvo učitavanje tokenizera može preuzeti javni rečnik; tekst poruka ne šalje se servisu za brojanje. Ako tokenizer nije dostupan, alat nastavlja rad sa grubljom procenom prema UTF-8 bajtovima, jasno označenom kao `method=utf8_bytes_div_4` i `encoding=null`. Raniji logovi se ne menjaju retroaktivno. Posle izmene ponovo pokrenite MCP proces da bi novi odgovori sadržali trace.

## Provera uštede

`uv run python -m scripts.benchmark_tokens --company Huspy` poredi prethodne i nove oblike odgovora koristeći aktuelnu tabelu i već sačuvane poruke iz audit loga. Ne poziva Gmail i ispisuje samo agregatne veličine. [TOKEN_BENCHMARK.md](TOKEN_BENCHMARK.md) dokumentuje merenje pre/posle i razliku između veličine odgovora MCP-a i stvarne naplate modela.

## Ograničenja

- Pretraga zaglavlja može propustiti relevantnu poruku ako se jedini dokaz o firmi ili poziciji nalazi u telu, ili ako regruter, ATS ili oglas koriste drugačiji naziv. Ista firma ili slična rola mogu dati nerelevantne rezultate; agent treba da ih razdvoji na osnovu celog sadržaja i hronologije. Arhiva je uključena, a spam, korpa i nacrti se izostavljaju.
- Pri proveri se ponovo listaju Gmail rezultati i preuzimaju zaglavlja. `only_unread` smanjuje ono što agent ponovo dobija i čita, ali ovo nije Gmail History API inkrementalna sinhronizacija. Beleži se vreme poslednje uspešne pretrage; greška pri pretrazi ga ne pomera.
- Server sam ne određuje status ni faze. Agent izvodi zaključke i navodi izvore; pregled celog sadržaja ne garantuje nepogrešivu klasifikaciju.
- `openpyxl` može izmeniti ili izgubiti neke napredne Excel elemente. Podržan je `.xlsx`, ne makroi. Identitet oglasa zavisi od firme, role i linka; promenjeni identitet može se povezati u lokalnom pregledu, a duplikati sva tri polja zahtevaju ručno rešavanje.
- Lokalni testovi: `uv run python -m unittest discover -s tests -v`. Plan odobrenog skupa od 15 oglasa nalazi se u `TEST_PLAN.md`.
