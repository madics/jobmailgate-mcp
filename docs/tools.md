# MCP alati i tok rada

## Tok rada i alati

1. `list_jobs(companies=null, status=null, title='', offset=0, limit=50, include_urls=false, include_inactive=false)` vraća stranicu oglasa i njihove ID-jeve. Firma se poredi tačno, uz zanemarivanje veličine slova i viška razmaka; `companies=['Huspy','Alpaca']` bira više firmi. `status=null` bira sve statuse, `status=''` samo prazne, a druga vrednost tačan tekst statusa. `title` je deo naziva role. Filteri se kombinuju pre paginacije; odgovor sadrži `total` i `next_offset`, uz najviše 100 oglasa po stranici. URL-ovi se uključuju sa `include_urls=true` kada treba razlikovati oglase istog naziva. Neaktivni identiteti se podrazumevano samo prebrojavaju; `include_inactive=true` vraća njihovu stranicu sa zasebnim `inactive_next_offset`, filtriranu po firmi i nazivu (stari status nije dostupan). `search_job(job_id, offset=0, limit=50, only_unread=false)` zatim pretražuje jedan odabrani oglas preko zaglavlja i već povezanih niti. Telo se ne traži u toj fazi; snippet se ne prosleđuje agentu. Klasifikacija kandidata je pomoćni signal, a konačnu odluku donosi agent.
2. `list_header_candidates(job_id, offset=0, limit=50, only_unread=false)` vraća već pronađene kandidate bez nove Gmail pretrage. `next_offset` omogućava sledeću stranicu; `limit` je od 1 do 100. `only_unread=true` izostavlja poruke čije je celo telo već pročitano u kontekstu tog oglasa. `search_all_jobs()` pretražuje svaki oglas i vraća zbirne podatke ili grešku po oglasu; zaglavlja se potom čitaju pojedinačno po oglasu. Koristite ovaj alat samo kada je obim svih oglasa zaista zatražen.
3. Agent procenjuje zaglavlja i poziva `read_candidate_messages(job_id, message_ids, view='clean')` za 1–50 odabranih ID-jeva. Podrazumevano dobija ceo `clean_body`, odabrana zaglavlja, oznake, vreme, identifikatore i metapodatke priloga. Originalna tela i tehnička zaglavlja se ne dupliraju u tom odgovoru. Prečišćavanje nije LLM sažimanje i ne dodaje novi poziv modelu; može izostaviti kontekst ili linkove. `view='full'` zato vraća originalne plain/HTML delove i sva zaglavlja. Kada je prečišćen tekst prazan, a original nije, poruka nosi `original_body_requires_review=true`. Tekst se dodatno ne skraćuje po broju znakova. Server interno i dalje preuzima celu poruku i beleži je u audit prema ranijem dogovoru; ovim se smanjuje sadržaj koji isporučuje agentu. Čitanje kandidata ne zahteva zasebnu korisnikovu potvrdu.
4. Agent razvrstava pročitane poruke po oglasu i prijavi pomoću `assign_candidate_messages(job_id, message_ids, case_id='', label='', source_job_id='', reassign=false)`. Za novu prijavu navodi `label`, a za postojeću `case_id`. Ako je kandidat pronađen uz drugi oglas iz tabele, `source_job_id` označava oglas kroz koji je pronađen. `reassign=true` dozvoljava ispravku ranijeg agentovog razvrstavanja. Eksplicitne ranije korisnikove odluke se čuvaju. Odvojeni pokušaji prijave za isti oglas imaju zasebne slučajeve.
5. `review_status(job_id)` prikazuje slučajeve, brojeve kandidata i vreme poslednje uspešne pretrage. `read_application_history(job_id)` vraća ranije upisanu istoriju. `read_approved_messages(job_id, since_epoch_ms='', view='clean')` i `read_new_approved_messages(job_id, view='clean')` vraćaju agentu dodeljene ili ranije ručno odobrene poruke. I oni podržavaju `view='full'`. Isporuke se pamte po prijavi i posle clean prikaza; za naknadnu proveru originala koristi se običan read alat sa `view='full'`, a ne alat koji isporučuje samo nove poruke.
6. Agent priprema predlog kroz `propose_excel_changes(job_id, proposal_json, run_id='')`. Predlog **ne menja tabelu**, vraća `ready_to_apply`. `apply_changes(proposal_ids)` primenjuje ga bez dodatne ručne potvrde, uz validaciju izvora, backup i proveru relevantnog stanja. Konflikt jednog oglasa ne blokira druge.

## Grupni tok (preporučeno)

Gmail upiti koriste naziv firme iz kataloga i kontrolisane varijante bez završnih
geografskih ili pravnih dodataka: npr. `PwC Serbia` uključuje i `PwC`, a
`Acme GmbH` i `Acme`. Višerečni brendovi poput `Field Materials` ne skraćuju se
na prvu reč. Upiti ostaju ograničeni na zaglavlja; agent ne zadaje proizvoljan
Gmail upit. Signal `company_alias` pokazuje kada je kandidat prepoznat preko
varijante naziva. To je kandidat za proveru, ne dokaz da pripada konkretnoj roli.

`search_jobs(job_ids, mode='updates')` prima 1–500 jedinstvenih ID-jeva iz aktuelnog
kataloga. Vraća `run_id`, `results` sa `job_id`, `total_candidates`,
`analysis_candidates`, `pending_proposal_ids` i `state`, kao i `metrics`.
Greška jednog oglasa ima `state='error'` i `error`; nije nula rezultata.
Odgovor nema tela poruka. `mode='reconcile'` uključuje sve kandidate.
`mode='cached'` otvara tok nad ranije otkrivenim kandidatima u kešu istog naloga,
bez Gmail poziva. Za oporavak koristi `read_candidate_messages(..., cache_only=true)`:
nedostajuće telo prijavljuje grešku, bez mrežnog preuzimanja. Keš ne proširuje dozvole.

Prosledi `run_id` alatima za zaglavlja, čitanje, razvrstavanje, istoriju, pregled
i predloge. Tada `search_job` čita postojeći tok bez nove Gmail pretrage, a
`list_header_candidates` paginira samo kandidate za analizu tog toka.
Bez `run_id` stari pojedinačni tok ostaje podržan. `only_unread` i dalje znači
„telo nije pročitano”, ne „analiza nije završena”. `search_all_jobs` koristi
grupni mehanizam za sve oglase, do istog limita od 500.

`complete_job_analysis(run_id, job_id, message_ids, outcome, note='', facts_json='')` beleži
odluku odvojeno od čitanja. `outcome` je `no_change`, `proposal_created` ili
`needs_attention`. Poruke moraju pripadati toku. Za neprazan skup `no_change` i
`proposal_created` obavezan je `facts_json`: `cases` sadrži ID prijave, eksplicitni
`applied_date`, pročitane i dodeljene `sources`, i faze sa `assigned_date`.
Server proverava datume, izvore i navedene vrednosti prema sačuvanim redovima.
Nepoznat datum ostaje `""`, uz `date_unknown_reason` sačuvan i u napomeni reda.
Nerelevantne poruke imaju `irrelevant:[{message_id,reason}]`; za njih ne treba
čitati telo. Svaki ID mora biti pokriven jednom od tih odluka. Dodeljeni izvori
prijave ne mogu se preskočiti kao nerelevantni. Slobodna napomena nije zamena za
strukturisane podatke. `proposal_created` zahteva **uspešno primenjen** predlog
iz istog toka. Prazan skup dozvoljen je
za uspešno pretražen oglas bez kandidata. Odgovor sadrži `state` i `remaining`.
Prekid pre ovog koraka ostavlja slučaj nezavršenim. `needs_attention` se ponovo
prikazuje. Sačuvaj napomenu o dvosmislenosti i izvore; ne predstavljaj
pretpostavku kao činjenicu. Odbijanje posle 30 dana važi samo na korisnikov zahtev.

`apply_changes(proposal_ids)` prima 1–500 jedinstvenih predloga, najviše jedan po
oglasu. Grupe imaju do 50 oglasa i 1 MiB JSON zahteva; pojedinačan prevelik predlog
dobija grešku. `results` vraća ishod po predlogu: `applied`, `conflict`, `error`,
`uncertain`, `not_attempted` ili `applied_format_changed`. Poslednji znači da su
vrednosti sačuvane, ali je promenjena prezentacija: ne ponavljati upis.
Već primenjen predlog ne šalje se ponovo. Neizvestan ishod zaustavlja naredne
grupe; novi poziv prvo proverava journal i dokument. Ako stanje nije potvrđeno,
alat blokira nastavak umesto slepog retry-a. Stari predlozi zadržavaju stare
provere i nisu automatski prepravljeni.

Za nastavak koristi `review_status(job_id)`: uz stare brojače vraća `recent_runs`
i `pending_proposal_ids`. Greške pretrage zahtevaju novu pretragu; čitanje već
otkrivenih kandidata ne pokreće je automatski.

Primer: `list_jobs` → `search_jobs` → `list_header_candidates` →
`read_candidate_messages` → `assign_candidate_messages` →
`propose_excel_changes` → `apply_changes` → `complete_job_analysis`.
Nepromenjen status nije dovoljan za `no_change`: poznati datumi prijave i faza,
novi izvori i napomene moraju biti sačuvani i kada status ostaje „Čekam”. Tek kada
su svi utvrđeni podaci već sačuvani može se završiti bez novog upisa.
Stari checkpoint-i bez potvrde sačuvanih podataka ostaju u evidenciji, ali ne
isključuju poruke iz nove analize. Oporavak iz keša ne zahteva Gmail pristup.
Novi tok proverava istorijske ID-jeve,
ali poznata zaglavlja i originalna tela koristi iz lokalnog keša. Keš ne daje
pravo čitanja poruke za drugi oglas.

Primer potvrde sačuvanih podataka (prosledi JSON kao tekst u `facts_json`):

```json
{"cases":[{"id":"CASE_ID","applied_date":"2026-11-06","status":"3 Cekam","sources":["MESSAGE_ID"],"stages":[]}],"irrelevant":[]}
```

Primer strukture predloga:

```json
{"job_status":"1 U toku","cases":[{"id":"CASE_ID","applied_date":"2024-01-01","status":"1 U toku","note":"Datum prema potvrdi","sources":["MESSAGE_ID"],"stages":[{"number":1,"assigned_date":"2024-01-03","description":"HR razgovor","note":"Termin 10. januara","sources":["MESSAGE_ID"]}]}]}
```

Izvor mora biti poruka koju je agent povezao sa odgovarajućom prijavom ili ju je korisnik ranije ručno odobrio za tu prijavu. Predlog sadrži kompletnu istoriju faza svake menjane prijave, jer predstavlja njeno novo kompletno stanje na listovima faza. List `Prijave` ima red po pokušaju; `Faza 1`, `Faza 2` itd. sadrže datume, opise i izvore. Odbijanje je status, ne faza. Nepoznat podatak ostaje prazan. Zaključak da prijava nije poslata zbog odsustva prepiske predstavlja procenu, ne dokaz. Statusi „Nemam uslove”, „Istekla prijava” i „Sumnjiv ili broken” ne menjaju se samo zato što mejl nije pronađen.

Za više prijava za istu firmu i rolu, kada odbijenica nije drugačije povezana sa određenom prijavom, agent koristi FIFO: prvu odbijenicu vezuje za prvu prijavu, drugu za drugu i tako redom, hronološki. Različite role obrađuju se odvojeno. Ako se konkretan dokaz ne slaže sa redosledom ili je hronologija nepotpuna, agent navodi tu neizvesnost.

## Trace i procena tokena

`trace.metrics` sadrži dostupna vremena faza u milisekundama, broj Sheets/Gmail
API zahteva, keš pogotke i `decoded_response_bytes`. Grupna pretraga i primena
imaju i sopstveni `metrics`; to su ista merenja, ne sabirati ih sa trace-om.
Veličina dekodiranog JSON-a nije veličina kompresovanog prenosa.
Sažetak pretrage uključuje broj jedinstvenih poruka; procena tokena za svaki
poziv nalazi se u `trace.token_usage`.

Svaki MCP poziv vraća polje `trace` i beleži događaje `mcp_tool_started` i `mcp_tool_completed` u `JOB_STATUS_LOG/audit.jsonl` (podrazumevano `JOB_STATUS_STATE/logs/audit.jsonl`). Trace sadrži `trace_id`, naziv alata, ishod, trajanje i `token_usage`. I događaji nastali unutar tog poziva, kao što su pretraga i čitanje kandidata, dobijaju isti `trace_id`. Paralelni pozivi imaju različite identifikatore. Greške validacije argumenata i izvršavanja takođe vraćaju trace uz MCP `isError=true`.

`token_usage.input_tokens` broji JSON argumenata, `output_tokens` JSON odgovora pre dodavanja polja `trace`, a `total_tokens` njihov zbir. Računa se lokalno pomoću `tiktoken` i kodiranja `o200k_base`, nad kompaktnim JSON tekstom sa Unicode znakovima bez dodatnog uvlačenja i razmaka. Broji se samo sadržaj odabranog prikaza: u clean prikazu prečišćeni tekst i metapodaci, a u full prikazu i originalna tela i tehnička zaglavlja. Sam trace, MCP omotač, definicije alata, prethodni razgovor, eventualno dupliranje `content`/`structuredContent` ili skraćivanje kod klijenta nisu uključeni. Raniji trace zapisi koristili su JSON sa uvlačenjem od dva razmaka; njihove istorijske vrednosti se ne menjaju.

Brojevi su označeni sa `is_estimate=true`: predstavljaju meru veličine odgovora, ne stvarnu potrošnju, keširanje ili naplatu Codex/Claude modela. MCP server nema te podatke. Prvo učitavanje tokenizera može preuzeti javni rečnik; tekst poruka ne šalje se servisu za brojanje. Ako tokenizer nije dostupan, alat nastavlja rad sa grubljom procenom prema UTF-8 bajtovima, jasno označenom kao `method=utf8_bytes_div_4` i `encoding=null`. Raniji logovi se ne menjaju retroaktivno. Posle izmene ponovo pokrenite MCP proces da bi novi odgovori sadržali trace.
