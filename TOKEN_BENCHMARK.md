# Merenje optimizacije MCP odgovora

Merenje od 19. novembra 2026. koristi radnu svesku sa 366 oglasa, dva Huspy oglasa i dve već poznate potvrde prijave. Brojanje koristi lokalni `tiktoken`, `o200k_base`. Rezultati predstavljaju veličinu sadržaja alata, a ne izmerenu naplatu modela.

## Pre i posle

| Deo toka | Pre: tokeni sadržaja | Posle: tokeni sadržaja |
|---|---:|---:|
| Izbor oglasa | 35.697 — svi oglasi, svi URL-ovi | 123 — samo dva Huspy oglasa |
| Zaglavlja za prvi oglas | 808 | 583 |
| Zaglavlja za drugi oglas | 769 | 546 |
| Čitanje dva mejla | 17.370 — oba originalna tela i sva zaglavlja | 795 — clean tekst i ključni metapodaci |
| Ukupno bez trace-a | **54.644** | **2.047** |

Novi tok je izvršen preko stvarnog MCP stdio procesa: `list_jobs(companies=['Huspy'])`, po jedan `search_job` za oba oglasa, zatim `read_candidate_messages` za dva različita kandidata. Tokeni novih odgovora uzeti su iz njihovih trace zapisa. Za oba search odgovora stari rezultat je rekonstruisan formatiranjem istog sadržaja sa prethodnim JSON uvlačenjem, kako bi poređenje izolovalo format umesto promene podataka. Stari katalog i tela poruka rekonstruisani su iz aktuelne radne sveske i sačuvanih audit snimaka, bez trace-a.

Sadržaj odgovora smanjen je za **52.597 tokena, odnosno 96,25%**. Kada se broji i ceo tekst vraćenog trace-a, nova četiri odgovora imaju ukupno **2.406 tokena**, pa je smanjenje prema starom toku bez trace-a približno **95,60%**. Argumenti novih četiri poziva imaju još **117 tokena**. MCP omotač, definicije alata, instrukcije i razgovor nisu u ovim zbirovima. Klijent može obraditi ili skratiti odgovor drugačije, pa ovo nije tačan broj tokena koje model obračuna.

Trace ID-jevi novog testa:

- `list_jobs`: `5ed865bcf9a047a2868073d189f36c4b`
- prvi `search_job`: `65acfe28b4304da08b59bebe4020d477`
- drugi `search_job`: `8800e2883a8442debe6825d4b8dbd9b3`
- `read_candidate_messages`: `e438787be4154b2fbb0fcc0298d84c51`

## Kako je ostvarena ušteda

1. Server filtrira oglase pre slanja agentu. Više firmi, status i naziv mogu da se kombinuju; prazan status bira se sa `status=''`. Podrazumevana stranica ima 50 oglasa, najviše 100, sa `total` i `next_offset`. URL-ovi i stari identiteti dostupni su na zahtev. Nema novog poziva modelu za filtriranje.
2. Sva tri alata za čitanje podrazumevano vraćaju `view='clean'`: jedan prečišćen tekst, ključna zaglavlja, ID-jeve, vreme, oznake i metapodatke priloga. HTML, ponovljeno plain telo i tehnički potpisi dostupni su kroz `view='full'`. To je izbor prikaza, ne LLM sažimanje. Prečišćen tekst se dodatno ne odseca po dužini. Ako je prazan dok original sadrži tekst, vraća se oznaka za proveru originala.
3. Svi odgovori koriste kompaktan JSON. Na ista dva clean mejla samo promena JSON formata smanjuje 961 na 795 tokena, približno 17,3%. Glavnina uštede ipak dolazi od izbora podataka.

Server i dalje interno preuzima punu poruku iz Gmaila i čuva pun sadržaj u auditu. Ovom izmenom ne smanjuje se broj Gmail API poziva niti se dodaje Gmail History API sinhronizacija. Već postojeći `only_unread=true` i čitanje samo novih povezanih poruka mogu dodatno smanjiti ponovno slanje, ali prethodno dostavljen sadržaj možda nije u kontekstu nove sesije, pa agent mora da sačuva ili učita potrebnu istoriju. Original se po potrebi ponovo dostavlja, što povećava tokene tog izvršavanja.

## Kako ovo utiče na trošak

`trace.token_usage.output_tokens` je izlaz MCP servera. Kada model čita taj sadržaj, on ulazi u modelov **ulazni kontekst**, pa se pri API naplati posmatra ulazna, odnosno eventualno keširana ulazna cena. To nije modelov izlazni tekst.

Ako je ulazna cena `P` novčanih jedinica za milion tokena, približna marginalna ušteda na jednom ovakvom toku, sa uračunatim novim trace tekstom, iznosi:

```text
(54.644 - 2.406) / 1.000.000 × P = 0,052238 × P
```

Za 100 sličnih izvršavanja to je približno 5,22 miliona manje tokena odgovora alata, pod uslovom da klijent te odgovore u celosti stavlja u kontekst. To ne znači isti procenat uštede celog izvršavanja: ostaju instrukcije, šeme alata, prethodni razgovor, modelovo rezonovanje i završni odgovor. Keširanje i ponovno uključivanje istorije u naredne zahteve takođe utiču na konačni obračun. Kod pretplatničkog plana tokeni se ne mogu direktno pretvoriti u umanjenje računa ovom formulom.

U ranijem Huspy izvršavanju katalog je filtriran u pomoćnom sloju pre prikaza modelu, a veliki odgovor je bio skraćen. Zato stari zbir predstavlja poređenje serverovih odgovora, ne dokaz da je model u tom prethodnom izvršavanju potrošio svih 54.644 tokena.

## Ponovljivo lokalno merenje

```powershell
uv run python -m scripts.benchmark_tokens --company Huspy
uv run python -m unittest discover -s tests -v
```

Benchmark čita samo tabelu i već postojeće audit snimke i ispisuje zbirne podatke. Ne poziva Gmail. Vrednosti se menjaju ako se promeni tabela ili skup pročitanih poruka. Posle nadogradnje treba ponovo pokrenuti MCP proces da bi agent video nove argumente alata i optimizovane odgovore.
