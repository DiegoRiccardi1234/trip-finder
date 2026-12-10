# Verifica 7.2.0 — 10 dicembre 2026

Caso reale: Torino → Matera il 23 o il 24/12, partenza dopo il lavoro (18:30),
ritorno l'1/01 sera o il 2/01. Prezzi del momento, non garantiti.

## Test automatici

- Suite locale: 509 passati, 35 saltati (i saltati richiedono dataset assenti
  nel workspace temporaneo).
- Nuovi test: attese notturne (`test_routing.py`), giorno dopo e orario minimo
  in composizione (`test_next_day.py`), orario del ritorno
  (`test_frontend.py`), IA (`test_ai.py`, `test_ai_connections.py`).

## Ricerche dal vivo (sorgente, workspace del repository)

`scripts/try_search.py` con `--depart-after`, solo bagaglio a mano e con stiva.

| Ricerca | Interrogazioni | Di cui giorno dopo | Itinerari |
|---|---|---|---|
| 23/12 dopo le 18:30, con giorno dopo | 785 | 258 | 25 |
| 23/12 dopo le 18:30, senza giorno dopo | 527 | 0 | 22 |

Le 258 richieste del giorno dopo sono soprattutto i vettori Albatross sulle
tratte intermedie: per le città non servite rispondono `NotServed` dal catalogo
in cache, senza rete. Compiti non vuol dire richieste HTTP.

### Difetto trovato e corretto durante la verifica

Con la sola modifica del giorno dopo, Trenitalia 21:22 → Bari 06:15 + FAL 07:49 →
Matera 09:32 non compariva, pur essendo combinabile (margine 94 minuti, minimo 15).
Causa: il composer potava le combinazioni parziali per orario di arrivo senza
conoscere l'ora minima di partenza. I viaggi diurni occupavano tutti gli 80 posti,
il ranker poi li scartava, e il notturno era già sparito. Ora la prima tratta è
filtrata per orario prima della potatura (con ripiego se non resta niente).
Dopo la correzione il 23/12 mostra due combinazioni via Bari con la FAL.

### Esito per il caso reale (partenza dopo le 19:00)

| Data | Soluzione | Arrivo | Cambi | Prezzo (mano / stiva) |
|---|---|---|---|---|
| 23/12 | Trenitalia 21:22 Porta Susa → Bari 06:15, FAL 07:49 → Matera | 24 09:32 | 1 | ~114 € (treno stimato) |
| 23/12 | Trenitalia 19:54 Porta Nuova → Bari 06:15, FAL 07:49 → Matera | 24 09:32 | 1 | 166 € |
| 23/12 | Itabus 19:25 Torino Stura → Bari 08:40, FAL 09:59 → Matera | 24 11:43 | 1 | 136 € |
| 23/12 | Trenitalia 19:10 → Bologna, Marino 22:00 → Matera | 24 07:20 | 1 | 179 € |
| 24/12 | Trenitalia 19:10 → Bologna, Marino 22:00 → Matera | 25 07:20 | 1 | 87,90 € |
| 1/01 | Marino diretto Matera 18:30 → Torino | 2 09:00 | 0 | 92 € |
| 1/01 | Itabus 19:15 → Bari, Intercity Notte 22:10 → Torino PN | 2 09:25 | 1 | 79,99 € |
| 2/01 | Intercity Notte Altamura 19:56 → Torino PN | 3 09:25 | 0 | ~82 € (stimato) |
| 2/01 | Marino diretto Matera 18:30 → Torino | 3 09:00 | 0 | 111 € |

Pullman e treni non cambiano prezzo con la stiva; cambia solo il volo
(per esempio Ryanair Bologna → Brindisi del 24/12: da 222 € a 267 €).

Limiti dichiarati: Italo non interrogabile; i prezzi Trenitalia «stimati» sono
soluzioni non acquistabili online al momento della ricerca; la FAL non circola
nei festivi (25/12, 1/01).

## IA dal vivo (server di sviluppo sulla 8099)

| Caso | Esito |
|---|---|
| Interpretazione, percorso legacy | ok, 0,9 s |
| Interpretazione, route OpenRouter | 429 upstream sul pool gemma (limite dell'host, non quota) |
| Interpretazione, route Gemini | ok, 3,3 s |
| Chat, route Gemini | `protocol_error`, poi corretto (schema nelle istruzioni): ok, 14,9 s |
| Runtime Claude Code | installato, autenticato; interpretazione ok 3,9 s, chat ok 6,4 s |

Gemini 3.8-flash troncava il JSON (16 token di uscita, ~577 di ragionamento):
con `reasoning_effort=low` chiude con `stop`. `minimal` viene rifiutato (400).

Pool OpenRouter gratuito di oggi: gemma-4 vivi ma con 429 upstream;
nemotron-3-super e glm-5.2 senza endpoint; nemotron-3-ultra,
nemotron-3.5-super-vl e muse-ember rispondono sui prompt brevi ma troncano sul
prompt di sistema reale. Il pool JSON resta solo gemma.

## Release e app personale

- Tag `v7.2.0`: `tests.yml` e `release.yml` verdi. Hash SHA-256 dei due ZIP
  scaricati uguali ai digest di GitHub; `verify_bundle.py` ok su entrambi
  (avvio, chiavi assenti, database conservato, aggiornatore che preserva i file).
- Migrazione dell'installazione personale dal layout piatto ad `app/` + `state/`
  con `migrate_installation` (stessa funzione di `--migrate-from`, chiamata dal
  sorgente per evitare la finestra modale finale). Backup accanto alla cartella,
  non cancellato. Dopo l'avvio: versione 7.2.0, profilo e ricerche salvate presenti.
- IA: chiave Google aggiunta; route parse/planning/advice/chat = OpenRouter con
  Gemini come fallback esplicito; connessione Claude Code attiva (piano max) ma
  fuori dalle route.
- MCP registrato in Claude Code con `claude mcp add --scope user`; `claude mcp get
  tripfinder` lo dà connesso.

### Prove sull'app personale (porta 8010)

| Prova | Esito |
|---|---|
| MCP da `claude -p`: get_context, start_search a due tappe, get_operation | ok; andata completata (25 soluzioni), ritorno ancora in corso dopo 12 interrogazioni in 25 s |
| Chat viaggi, route OpenRouter→Gemini | risposta in 93 s; nessuna proposta di profilo; un modello in timeout prima della risposta |
| Chat viaggi, solo Gemini | risposta in 71 s, proposta `max_changes=1` creata |
| Chat viaggi, Claude Code | risposta in 15 s, proposta `max_changes=1` creata |
| Interfaccia: andata e ritorno con «Ritorno dopo le 17:00» | campo visibile (misurato a schermo), ritorni tutti dopo le 17:00, Trenitalia + FAL al 3° posto |

Le proposte restano in attesa: si confermano solo dall'app.

### Da migliorare (non in questa versione)

- `tripfinder_get_operation` restituisce l'intera lista degli itinerari: dal
  quarto poll il client MCP la riversa su file perché troppo grande. Serve una
  forma compatta (prime N soluzioni per tappa) o un'attesa lato server.
- OpenRouter gratuito oggi è lento o in 429 sul pool gemma: per la chat
  Gemini primario risponde prima.
