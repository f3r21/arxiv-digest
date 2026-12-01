# Notas y surveys de arquitectura (2026-11-17)

Documento compañero de [`architecture-review-2026-11-17.html`](./architecture-review-2026-11-17.html) y [`sota-review-2026-11.md`](./sota-review-2026-11.md). Consolida el plan de refactorización original, las decisiones registradas al inicio de la revisión y los 3 surveys línea-a-línea que originaron los 9 candidatos del reporte HTML.

> **Estado (2026-11-30):** La refactorización derivada de esta revisión se completó en `main` en los commits `de289ee`..`18e0812` (deep modules en `digest`, `listener` y `subscriptions`, `translator` plegado en `digest/translation.py`, tests de contrato JSON entre servicios, `GLOSSARY.md`, ADRs en `docs/adr/`, cierre de los surveys línea-a-línea y documentación actualizada).

---

## 1. Plan de refactor original

# Refactor del repo con las skills de Matt Pocock

## Context

El usuario quiere refactorizar todo arxiv-digest (4 servicios Python, ~3.700 líneas: `subscriptions/main.py` tiene 683, `digest/main.py` 274, `subscriptions/db.py` 251) usando https://github.com/mattpocock/skills, ya instalado como plugin v1.3.1 en `~/.claude/plugins/cache/mattpocock/mattpocock-skills/1.3.1/`. El bake-off de diseño queda en pausa en la rama `bakeoff/base`.

Lo que respondió el usuario:
- **Objetivo:** mantenibilidad general, es decir, testeabilidad y navegabilidad para la IA. No hay una feature concreta por delante.
- **Código copiado entre servicios** (tokens itsdangerous en 3 copias, `subscriber_repo.py` en 2 y el esquema SQLite declarado en 2 lugares): la regla "sin código compartido" **se puede discutir**.
- **Ritmo:** primero el reporte, luego el usuario elige. Se trabaja un candidato por sesión.

Para un refactor de todo el repo, el plugin no trae una skill `/refactor`. Su flujo es este: `improve-codebase-architecture` (encuesta → reporte HTML → el usuario elige) → `grilling` sobre el candidato elegido → `to-spec` → `to-tickets` → `implement` / `tdd` → `code-review` → `pr`. `improve-codebase-architecture` tiene `disable-model-invocation: true` y no aparece entre las skills de la sesión, así que lo sigo leyendo su `SKILL.md` y su `HTML-REPORT.md` en la ruta del plugin.

## Pasos

### 1. Encuesta (no toca código)
- Seguir `skills/engineering/improve-codebase-architecture/SKILL.md` y cargar `codebase-design` para el vocabulario: module, interface, depth, seam, adapter, leverage, locality y el deletion test.
- No existen `GLOSSARY.md` ni `docs/adr/`. El vocabulario de dominio sale de `CLAUDE.md`, `docs/ARCHITECTURE.md` y README: subscriber, digest, issue, snapshot, reply, archive, category, keywords.
- Alcance: el repo entero, porque el historial (42 commits) no tiene hot spots claros. Se le pide prioridad a lo que más cambia y concentra lógica: `subscriptions/main.py`, `digest/main.py`, la frontera de la BD compartida y los tokens copiados.
- Explore con 1 subagente, o 3 en paralelo con alcances disjuntos (subscriptions | digest+translator | listener + duplicados entre servicios). Cada uno devuelve fricciones con `file:line`, sin proponer interfaces.
- Restricciones que el reporte debe respetar: VM de 1 GB con límites de memoria en `docker-compose.prod.yml`; el touch de `/tmp/alive` en los loops de digest y listener; los salts `confirm`/`unsubscribe`/`manage` idénticos; un solo archivo SQLite en WAL; cuotas de arXiv, MyMemory y Mailsac.

### 2. Reporte HTML
- Escribirlo en `$TMPDIR/architecture-review-<timestamp>.html`, fuera del repo, con el scaffold de `HTML-REPORT.md`: Tailwind y Mermaid por CDN; si no renderiza, CSS inline y SVG a mano.
- Una tarjeta por candidato con: archivos, problema, solución, beneficios (locality/leverage, qué tests mejoran), diagrama antes/después y badge `Strong` / `Worth exploring` / `Speculative`. Cierra con la **Top recommendation**.
- Abrirlo con `open`, dar la ruta y preguntar **"¿Cuál quieres explorar?"**. Aquí se para.

### 3. Por cada candidato elegido (una sesión cada uno)
1. `grilling`: restricciones, qué queda detrás del seam y qué tests sobreviven. `domain-modeling` crea o actualiza `GLOSSARY.md` y ofrece un ADR en `docs/adr/` si se rechaza algo con una razón de peso. Si se toca la regla de código compartido, la decisión queda como ADR.
2. `to-spec` → `to-tickets`: leer sus `SKILL.md` en el plugin. El tracker es markdown local en `.wayfinder/refactor/`, igual que el toolkit de diseño, excluido con `.git/info/exclude`.
3. Implementar en la rama `refactor/<candidato>` desde `main`, con `tdd` (red-green-refactor) y commits Conventional (`refactor(digest): ...`), sin atribución a IA.
4. `code-review` (Standards + Spec) y luego `pr` para el cuerpo del PR. El push y el PR se hacen solo con aprobación del usuario.

## Verificación
- Encuesta: `git status` limpio después del paso 2. El único archivo nuevo es el HTML en `$TMPDIR`.
- Cada refactor:
  - `docker compose up -d --build` y `./tools/run_tests.sh` en verde antes y después.
  - `python tools/render_digest_fixture.py`, el script del fixture congelado (hoy está solo en la rama `bakeoff/base`), para que el email no cambie.
  - `docker compose exec digest python -c "from main import run_digest; run_digest()"` más `python3 tools/send_test_reply.py "1 3"` y revisar en MailHog (http://localhost:8025) que llegan el digest y la respuesta con PDFs.
- Si se crea un paquete compartido: `docker compose -f docker-compose.prod.yml config` y build de las 4 imágenes, revisando la memoria contra los límites de prod.

---

## 2. Decisiones y contexto del proyecto

On 2026-11-17 the user paused the design-toolkit bake-off (branch `bakeoff/base`, tracker `.wayfinder/design-toolkit/`, ticket 09 waiting on Resend key + Gmail login) and switched to refactoring the whole repo with the mattpocock/skills flow, plus a SOTA review of migrations/stack/optimizations.

- Architecture survey (improve-codebase-architecture): 9 deepening candidates, top pick = "Daily issue" delivery module in digest (snapshot saved before send). HTML report lived in $TMPDIR (architecture-review-20261117-*.html).
- SOTA review: `docs/research/sota-review-2026-11.md` (untracked on main), 77 ranked recommendations with a 4-stage roadmap; stage 1 = risk containment (proxy IP trust for rate limit, confirmation-email budget, side-effect-free GET /unsubscribe, real deletion + truthful privacy policy, Mailsac poll interval, PDF licensing → links).
- User decisions: goal is general maintainability; the "no shared Python code across services" rule is open for discussion (research leans to token contract tests instead of a common package); one candidate per session: grill → to-spec → to-tickets → TDD → code-review → PR.

**Why:** the user called this "a much more important task" than the bake-off.
**How to apply:** when resuming, start from the survey candidates/roadmap above and ask which candidate or stage to take; don't restart the bake-off unless asked. See [[bakeoff-paused]].

---

## 3. Survey: `subscriptions/`

## Friction points in `subscriptions/`

Paths are relative to `subscriptions/`. Each item ends with its dependency category and a deletion-test read.

**Subscribe → confirm → manage → unsubscribe**
1. `main.py:313-322` vs `main.py:476-485`: the subscription preference rules are written out twice in the handlers. That covers `validate_codes`, the empty-list check, `> 20` → "maximo 20 categorias", `_parse_keywords` and the clamp `max(1, min(int(max_papers), 30))`. No module owns "valid preferences", so the rules have no locality and their messages are HTTP-shaped. In-process. Deletion test: there is nothing to delete; the complexity is already spread across both handlers.
2. `main.py:286-297` `_validate_email_or_400` raises `HTTPException` from inside domain validation. The disposable blocklist comes from env at import (`main.py:39-43`). It is not tested directly, and no test covers the blocklist. In-process.
3. The "active subscriber" invariant is encoded three different ways:
   - `manage_get` calls `get_subscriber_by_id` and then `find_by_email` (`main.py:437-438`), two queries to learn that the subscriber is active.
   - `manage_post` relies on `WHERE unsubscribed_at IS NULL` in `db.update_subscription_for` (`db.py:197`).
   - `_do_unsubscribe` (`main.py:386-395`) does not check at all and re-stamps `unsubscribed_at`.

   `Subscriber` (`db.py:15-21`) has no unsubscribed/source/confirmed fields, so callers cannot ask. Local-substitutable (SQLite). Deletion test: `db.py` concentrates.
4. `db.insert_subscriber` (`db.py:125-159`) is really an upsert: it reactivates, overwrites prefs and resets `confirmed_at`. It also has a `lastrowid` fallback branch. The name hides this, and `seed_from_env` and `confirm` both depend on it. Local-substitutable.
5. Confirm ordering:
   - `subscribe` stores the pending row (`main.py:330`) before sending the email (`:333`). An SMTP failure returns 502 and leaves the pending row behind.
   - `confirm` takes the email from the token (`main.py:346`) and ignores `pending["email"]` (`:360`), so the two can disagree silently.
   - `pending_confirmations.created_at` is never read and no cleanup exists. Each subscribe gets a new token and therefore a new hash, so rows pile up per email.

   Local-substitutable plus true external (SMTP).
6. `subscribe_attempts` is write-only. It is written at `db.py:246-251` / `main.py:311`, and a grep finds no reader anywhere in the repo. Real rate limiting is slowapi in memory (`main.py:54,301`), keyed on `get_remote_address`. I did not check whether Caddy forwards the client IP. Deletion test: deleting `log_subscribe_attempt` and the table removes complexity outright, so it just moves nothing.
7. Link building is scattered:
   - The confirm URL is built in `email_outbound.py:43`.
   - The manage URL is built at `main.py:369` and the unsubscribe URL at `main.py:455`.
   - `PUBLIC_BASE_URL` is read separately at `main.py:37` and `email_outbound.py:19`.
   - digest builds its own links.

   Understanding the "manage link" means visiting `tokens.py`, `main.py`, `digest/manage_tokens.py` and `listener/tokens.py`. In-process plus remote-owned.

**Tokens, email, config**
8. `tokens.py:14-56` is shallow: six one-line wrappers over itsdangerous. But the salts (`:14-16`) are the real invariant, and they are copied in `digest/unsubscribe_tokens.py:20`, `digest/manage_tokens.py:19` and `listener/tokens.py:18,25`. Deletion test: deleting `tokens.py` scatters the salts further, so it concentrates. Manage tokens have no TTL and no revocation, and a reactivated subscriber keeps the same id, so old manage links keep working.
9. `tokens.py:8-12` raises at import if the secret is missing and reads `CONFIRM_TTL_HOURS` at import. The only seam for changing these is env before first import (`tests/conftest.py:8-12`), so TTL expiry cannot be tested without reloading the module.
10. `email_outbound.py:26-39` builds the SMTP client inline and reads `SMTP_*` at import. The only seam is monkeypatching `main.email_outbound.send_confirmation` (`tests/test_validation.py:17`). Template rendering (`email_confirm.txt/.html`) is never exercised. True external (SMTP/Resend). The module is reasonably deep. Deletion test: it concentrates.
11. `main.py:32-35`: `basicConfig` uses format `"... INIT: %(message)s"` and the messages already start with `RESULT:`/`ERROR:`. Every line therefore comes out as `INIT: RESULT: ...`.

**Schema ownership**
12. `db.py:65-86` declares the digest-owned tables (`subscriber_seen_papers`, `subscriber_last_digest`, `digest_issues`), and `digest/subscriber_repo.py:52-70` re-declares them. They have already drifted: the digest copy has no `REFERENCES subscribers(id) ON DELETE CASCADE`, so the resulting schema depends on which service starts first. The cascade never fires anyway, because unsubscribe is a soft delete. Local-substitutable, with a remote-owned writer. Locality is broken.
13. `db.py:24-35`: `_conn` runs `mkdir` and `PRAGMA journal_mode=WAL` on every call. The test seam is the module globals `DATA_DIR`/`DB_PATH`. There are three other independent `/app/data` roots: `main.py:48` (preview), `archive_repo.py:18`, and `digest/main.py:41-42`. Tests patch only the db one.

**Archive, preview, admin**
14. The archive JSON contract is implicit. The writer is `digest/main.py:93-110`; the reader `archive_repo.py:76-82` re-guesses keys with fallbacks. Remote-owned, over the filesystem.
15. `archive_repo.py` does not validate `category`. The path-traversal guard is `cats.is_valid_code` in each caller (`main.py:552,595,651`), and that invariant leaks to every caller. `archive_repo.iter_all_editions` (`:85-89`) is unused, and `sitemap_xml` re-implements it (`main.py:179-186`). Deletion test: `archive_repo` is fairly deep, so it concentrates. The leak is in where the guard lives.
16. `main.py:168-188` (sitemap) and `main.py:592-639` (Atom feed) build XML by hand inside the handlers, with manual `&<>` escaping and CDATA patching (`:610,616`). `archive_category` (`:568-580`) reads every edition file to show the first title.
17. Category-name lookup is duplicated:
   - The `_CATEGORY_NAMES` cache (`main.py:520-528`).
   - A separate `catalog_lookup` (`main.py:536`).
   - `categories_catalog`, which offers no name lookup at all.

   Deletion test: the cache just moves.
18. `main.py:647-649`: correctness depends on route order (`feed.xml` must be declared before `{date_str}`), and this is documented only in a docstring.
19. Preview (`main.py:213-274`) keeps a TTL cache in module globals, reads a file that digest writes (`digest/main.py:41`), and falls back to a mock. It is untested. Remote-owned file.
20. Admin (`main.py:669-683`) is gated by an env flag checked per request, has no auth, serializes inline, and is untested. `seed_from_env` (`main.py:94-122`) runs in the lifespan and is untested. `TestClient(main.app)` is not used as a context manager, so the lifespan never runs in tests.

**Test coverage reality**
21. Over HTTP, only `/subscribe` (validation paths), `/health` and `/categories.json` are tested. There are no tests for:
   - `/confirm`, `/manage` GET/POST or `/unsubscribe` GET/POST.
   - archive, feed, sitemap or preview.
   - the full subscribe → confirm round trip (`hash_token` at store vs pop, payload → `insert_subscriber`).
22. Some tests assert nothing:
   - `test_validation.py:80-90` `test_subscribe_clamps_max_papers` has no assertions, and its comment points to "otro test" that does not exist.
   - `test_validation.py:18` sets a stray `main.sent_log`.
   - `test_db.py:75-78` `test_log_attempts` has no assertions.
23. Pure functions are tested in isolation while the bugs would live in their callers:
   - `cats.validate_codes` is well tested, but the empty/`> 20` rules live in two handlers.
   - `tokens` round-trips are tested, but manage tokens, TTL expiry and confirm-token-as-manage are not.
   - The `db` CRUD is tested, but the "active" semantics in the callers (item 3) are not.

## What I did not check
- Templates (`templates/*.html`, the `email_confirm.*` files) and `static/`.
- Whether Caddy sets `X-Forwarded-For` / whether slowapi sees the real client IP.
- The Dockerfile and `requirements.txt` versions.
- How the listener reads `subscriber_last_digest`.
- The full `digest/subscriber_repo.py` beyond the schema block.
- Concurrency of the WAL writes across services.
- I did not run the tests.

---

## 4. Survey: `digest/` + `translator/`

## Survey of digest/ and translator/ (read-only)

I read every .py file in both dirs in full: digest main.py, arxiv_client.py, filter_engine.py, email_sender.py, subscriber_repo.py, unsubscribe_tokens.py, manage_tokens.py (not in your list), translator_client.py (not in your list), the 3 test files plus conftest.py, and translator/main.py. I only grepped the templates. Categories: in-proc, SQLite (local-substitutable), remote-owned, external. Deletion test results: "concentrates" or "moves".

**run_digest is a long procedure, not a deep module.** It cannot be tested end-to-end without network today.
1. `digest/main.py:191-253`: one function does subscribers, fetch, issue number, archive, per-sub loop, finalize and ping. Every step's error mode is decided inline (empty fetch at :205 pings "fail"; per-sub `except Exception` at :243 just logs). Nothing tests it. Deps: all 4 categories.
2. `main.py:229-237`, ordering leak: `save_last_digest_for` runs BEFORE `send_digest_to`, and `mark_seen_for` runs AFTER. If SMTP fails, the snapshot is already overwritten, so a reply through the listener maps numbers to a digest the user never got. If mark_seen fails after a send, the papers are re-sent the next day. The invariant "snapshot equals what was emailed" lives only in line order. SQLite + SMTP.
3. `main.py:210` vs `:248`: `next_issue_number()` reserves a row (0/0) before the loop. A crash mid-loop leaves an orphan issue, and the number is used even when nobody gets mail. SQLite.
4. Inline dependency creation (no seam except monkeypatching module globals):
   - `main.py:57-61` urllib for healthchecks (external)
   - `email_sender.py:103` `smtplib.SMTP(...)` (external)
   - `arxiv_client.py:39` `feedparser.parse` (external)
   - `translator_client.py:18` `requests.post` (remote-owned)
   - `subscriber_repo.py:17-18,33` hard-coded `/app/data` path (SQLite)
   Every test reaches in with `monkeypatch.setattr(main, ...)` or `patch("arxiv_client.feedparser.parse")`.
5. `main.py:241-242`: the `/preview` side effect is keyed on `SEED_SUBSCRIBER_ID = 1` (:43). That convention is owned by subscriptions startup. In-proc, plus a cross-service invariant.

**Shallow modules (deletion test)**
6. `translator_client.py:1-43`: 2 functions, and the interface (url, never raises, returns copies) is about as big as the implementation. Deleting it just moves the code into main. The real decision ("empty URL disables translation") lives in `main.py:215,227`, not in the module. Remote-owned.
7. `unsubscribe_tokens.py:1-22` and `manage_tokens.py:1-21` are near-identical (same SECRET/PUBLIC_BASE_URL reads, salt differs). Deleting them just moves the code. They are also copied in `subscriptions/tokens.py` and `listener/tokens.py`, so salt drift breaks links. In-proc.
8. `filter_engine.py:8-27`: `load_filters` (filters.yml) is dead, with no caller anywhere. Deleting it concentrates (loses nothing). In-proc.
9. `subscriber_repo.py`: 7 thin SQL wrappers, each opening its own connection. There is no transaction around snapshot + seen (see #2). Deleting it just moves the code. SQLite.
10. `main.py:66-167`: `_write_archive` and `_write_public_preview` each hand-serialize a paper dict shape that the consumers re-assume (`subscriptions/archive_repo.py:18,81`, `subscriptions/main.py:49`). In-proc + filesystem.

**Pure functions tested in isolation while the bugs live in main.py (no locality)**
11. `filter_engine.py:51`: `p["match_reason"] = ...` MUTATES the input dicts. `main.py:175,184` passes dicts aliased from the shared `raw` list, so one subscriber's match_reason leaks onto objects that later subscribers see. `test_filter_engine.py` never checks for mutation. In-proc.
12. The author-matching branch (`filter_engine.py:44-47`) is tested (`test_filter_engine.py:45`), but main always passes `"authors": []` (`main.py:184`), so the branch can't run in prod. The no-keywords path ("categoria") is in main, not in filter_engine. In-proc.
13. `email_sender.py:81`: view_in_browser links to `/archive/{subscriber.categories[0]}/{date.today()}`. The archive is keyed by each paper's FIRST arXiv category, on the UTC date (`main.py:85,89`), so the link can 404 and the two dates can disagree. Two modules hold one invariant. In-proc + filesystem.

**digest and translator**
14. They talk over HTTP JSON `{text, source, target}` → `{translated, cached}` (`translator_client.py:18-24` ↔ `translator/main.py:26-34,99`). The client is a pseudo-seam with ONE adapter (requests). Disabling translation is an `if` in main, not a second adapter. Remote-owned.
15. `translator/main.py:82,89,112`: a MyMemory failure or quota hit returns the English chunk, and that result is CACHED forever (until restart). After a quota day, those texts stay English. The cache (:23) is unbounded in a 50-150 MB container. External (MyMemory).
16. Timeout mismatch: the client waits 5 s (`translator_client.py:10`), but the server calls MyMemory sequentially at 10 s per chunk (`translator/main.py:77,106-110`). Long abstracts time out in digest (falling back to English) while the server finishes and caches. Remote-owned.

**Schema and config leaks**
17. `subscriber_repo.py:51-70` re-declares 3 tables WITHOUT the `REFERENCES subscribers(id) ON DELETE CASCADE` in `subscriptions/db.py:65-86`. If digest creates them first, the FKs never exist. The `Subscriber` dataclass is also duplicated (`subscriptions/db.py:15-21`, `listener/subscriber_repo.py:15`). The `papers_json` shape is implicitly shared with `listener/subscriber_repo.py:51-63`. SQLite.
18. Env vars read at import time: `email_sender.py:20-28`, `unsubscribe_tokens.py:7-8`, `manage_tokens.py:12-13` (PUBLIC_BASE_URL is read 3 times), `arxiv_client.py:16`, `main.py:38-44`. TRANSLATOR_URL alone is read per run (`main.py:215`). That is why `tests/conftest.py:5-6` has to set env vars before import. In-proc config.
19. `arxiv_client.py:16`: a personal contact email is the hard-coded default for the User-Agent. External.

**Test coverage**
- Covered: `_build_search_query`, `_fetch_with_retry` (feedparser patched), `apply_filters`, and `_papers_for_subscriber` with `get_unseen_for` stubbed.
- Not covered: `run_digest` (ordering, error paths, health pings), `fetch_papers` entry parsing (id/version stripping at :89-90), subscriber_repo SQL (no temp-DB fixture, unlike subscriptions), email rendering and headers, token URLs, archive/preview writers, translator_client, and translator/main.py (no tests at all).

**Not checked:** templates beyond grep, the listener's full use of `papers_json` keys, the subscriptions archive renderer, Dockerfiles and compose healthchecks in detail, git history, and running the tests.

---

## 5. Survey: `listener/` + duplicación entre servicios

## Scope A: listener (all 15 .py files read, plus Dockerfile)

**The inbox seam is real but the tests never cross it.** There are two adapters, `MailhogBackend` in dev and `MailsacBackend` in prod (`inbox/__init__.py:13-16`), so by "one adapter = hypothetical seam, two = real seam" this is a real seam. But `tests/` has no fake backend and no adapter test. The Protocol (`inbox/base.py:14-23`) leaves out parts of the interface:
- **Message shape:** it is an untyped dict described only in the docstring (`base.py:3-9`).
- **Self-filtering:** only Mailhog drops `SELF_ADDR` (`mailhog.py:49`). Mailsac has no such filter.
- **Error mode:** the Protocol promises "Lista vacia ante errores" (`base.py:18`), but `mailhog.py:46-51` indexes `m["To"]`, `m["From"]` and `m["Content"]` outside the try, so a malformed item raises. `main.py:93` is the only catch. Category: true external (Mailsac) / local-substitutable (MailHog). Deletion test: concentrates.

**Mailsac spends API quota on messages already handled.**
- `mailsac.py:56` calls `_fetch_body` for every listed message.
- The `is_processed` check only runs later, at `main.py:85`.
- Result: N+1 API calls on every poll, against the monthly cap. True external.

**main.py's loop can't be tested without network.**
- `_process_message(msg, backend)` (`main.py:31`) takes the backend as a parameter.
- But it reaches its other 7 collaborators through module-level imports (`main.py:13-19`): `find_by_email`, `get_last_digest_for`, `download_pdfs`, `send_reply`, `mark_processed`, and the two token builders.
- `main()` (`main.py:82-96`) is an infinite `while True` with sleep and the `/tmp/alive` touch built in.
- A test would need 5+ monkeypatches plus writable `/app/data` and `/app/pdfs`. There are no tests for `main.py`.
- Locality is low: the flow decisions in the reply (drop, retry, mark-processed order) live only here.

**Bugs sit in the calling code, while only the pure functions are tested.** `test_reply_parser.py` covers `parse_reply`. Untested, in `main.py`:
- `main.py:60-71`: if every download fails (`pdfs == []`), the message is marked processed and deleted with no reply, so the user gets silence.
- `main.py:62` raising (SMTP failure) leaves the message unmarked. It is retried every `POLL_INTERVAL_S`, which re-downloads from arXiv each time and leaves files in `/app/pdfs`, because cleanup only runs after a successful send (`email_sender.py:97`). Categories: true external (SMTP, arXiv PDFs).
- `main.py:65` passes the *requested* `numbers`, not the ones that downloaded, into `send_reply`. `reply.txt:6` then says "You asked for papers 1, 3, and 50" even when 50 was out of range and skipped.
- `main.py:24`: the `basicConfig` format `"%(asctime)s INIT: %(message)s"` puts `INIT:` in front of every line, so they read `INIT: ERROR: ...`, which breaks the log-tag convention.

**SQLite errors turn into "unknown sender".**
- `subscriber_repo.py:43-45` catches `OperationalError`, which covers a locked DB and not just a missing one, and returns `None`.
- `main.py:35-38` then marks the message processed and deletes it, so a real subscriber's reply is lost for good.
- Same pattern for the snapshot: `subscriber_repo.py:58-59` returns `[]`, and `main.py:50-56` drops the message.
- Category: local-substitutable (SQLite). Deletion test: just moves, because the error mode is swallowed rather than handled.

**pdf_downloader holds domain logic.** It maps reply number to paper with `papers[n - 1]` (`pdf_downloader.py:31-34`), which depends on the snapshot order written by `digest/main.py:107-111`. Nothing spells that out as an interface. Deletion test: concentrates (slug, 10 MB cap, cleanup on failure). Category: true external (arXiv).
- `test_download_pdfs_skips_out_of_range` (`test_pdf_downloader.py:16-21`) does not monkeypatch `PDFS_DIR`, so `mkdir /app/pdfs` (`pdf_downloader.py:28`) will probably fail on a host run, contrary to CLAUDE.md's host-test claim. I did not execute it.
- `test_pdf_downloader.py:35` is a dead `__enter__` assignment.

**listener/db.py has dead code.** `LAST_DIGEST_JSON` and `get_last_digest_papers` (`db.py:11, 51-55`) are left over from single-user mode and have no callers. Its connection (`db.py:17`) sets no timeout and no WAL, unlike the other repos. The DB paths (`db.py:9`, `subscriber_repo.py:10`) are hardcoded to `/app/data` with no tests. Deletion test for `db.py`: concentrates (idempotency).

**Shallow modules:**
- `tokens.py` is 26 lines: deletion just moves it. Its real interface (the shared salts, the secret, the URL paths `/manage?token=` and `/unsubscribe?token=` matching `subscriptions/main.py:398, 426`) is cross-service and not visible locally.
- `email_sender.py`: concentrates (MIME, attachments, SMTP), but SMTP config is read at import time (`:15-22`), so the module can't be tested without patching.
- `reply_parser.py`: deep, with a small interface; concentrates.
- `tests/conftest.py:1-5` does not set `SUBSCRIPTIONS_SECRET`, which contradicts CLAUDE.md.

## Scope B: concrete divergences between the copies

**Tokens**
- **Missing secret:** `subscriptions/tokens.py:9-10` raises `RuntimeError` at import. `digest/unsubscribe_tokens.py:18-19`, `digest/manage_tokens.py:17-18` and `listener/tokens.py:16-17, 23-24` quietly return `#…-disabled` placeholder URLs.
- **Placeholder URL ends up in a header:** `List-Unsubscribe` is conditional on the URL being truthy (`listener/email_sender.py:76`), and the placeholder always is. `digest/email_sender.py:96` sets the header unconditionally.
- **Shape of the code:** subscriptions builds its serializers once at module level (`:14-16`), while digest/listener build one per call (`unsubscribe_tokens.py:20`, `listener/tokens.py:18, 25`). Digest splits manage and unsubscribe into 2 files, listener uses 1.
- **Salt strings** are repeated as literals in 5 places (`subscriptions/tokens.py:14-16`, `digest/unsubscribe_tokens.py:20`, `digest/manage_tokens.py:19`, `listener/tokens.py:18, 25`). They are identical today.
- **max_age:** only confirm has one (`CONFIRM_TTL_HOURS`, `subscriptions/tokens.py:30`). The unsubscribe/manage reads (`:43, :54`) have no max_age, so those links never expire.
- **URL ownership:** `PUBLIC_BASE_URL` defaults to `http://localhost:8000` in digest/listener (`listener/tokens.py:12`, `digest/unsubscribe_tokens.py:8`), while the route paths are owned by `subscriptions/main.py`.
- **Tests:** only subscriptions tests tokens (`subscriptions/tests/test_tokens.py`). Nothing checks that the digest or listener copies round-trip through `read_*_token`.

**DB access**
- **Schema declared twice:** `subscriptions/db.py:65-79` declares `subscriber_seen_papers` and `subscriber_last_digest` with `REFERENCES subscribers(id) ON DELETE CASCADE`. `digest/subscriber_repo.py:52-63` declares the same tables without the FKs, so whichever service starts first decides the constraints. `digest_issues` matches (`db.py:81-86` vs `subscriber_repo.py:64-69`).
- **Pragmas:** subscriptions and digest set `WAL` plus `foreign_keys=ON` and commit (`db.py:28-33`, `digest/subscriber_repo.py:34-39`). `listener/subscriber_repo.py:24` sets only WAL and never commits. `listener/db.py:17` sets neither and has no timeout.
- **Row mapping:** `subscriptions/db.py:97-104` has `_row_to_subscriber` (5 fields, `SELECT *`). `digest/subscriber_repo.py:79-88` maps the same 5 fields inline with a named-column SELECT. `listener/subscriber_repo.py:14-17, 39` has a separate 2-field `Subscriber` (`id`, `email`).
- **find_by_email:** `subscriptions/db.py:107-114` lets `OperationalError` propagate and calls `.strip()` on a possibly-None value. `listener/subscriber_repo.py:32-45` guards against None and swallows `OperationalError`.
- `DATA_DIR`/`DB_PATH` are hardcoded identically 3 times (`subscriptions/db.py:11-12`, `digest/subscriber_repo.py:17-18`, `listener/subscriber_repo.py:10-11`). Only subscriptions tests monkeypatch them.

**Email sending**
- **SMTP setup:** the `SMTP_*` and `FROM_ADDR` env reads are copied 3 times (`subscriptions/email_outbound.py:13-18`, `digest/email_sender.py:20-25`, `listener/email_sender.py:15-20`). Timeouts differ: 15s in subscriptions (`:33`), 20s in digest (`:103`) and listener (`:90`).
- **Reply-To:** set by digest/listener (`digest:26, 89-90`, `listener:21, 73-74`), absent in subscriptions (`email_outbound.py:26-32`).
- **List-Unsubscribe:** digest sends https plus a `mailto:` (`digest/email_sender.py:96-99`). Listener sends https only (`listener/email_sender.py:78`). Subscriptions sends no `List-*` headers. The `List-Id` string is duplicated (`digest:95`, `listener:77`).
- **Jinja:** digest registers custom filters (`digest/email_sender.py:49-50`); the other two don't. All three create a module-level Jinja env from `./templates`.

## Build and deploy: does this allow shared code?

Each service is built from its own directory:
- `docker-compose.yml:5, 45, 72` use `build: ./subscriptions`, `./digest`, `./listener`.
- `tools/build_and_push.sh` runs `docker build ... "./$svc"`.
- Each Dockerfile does `COPY *.py ./` (e.g. `listener/Dockerfile:8`).

A top-level shared package would sit outside every build context. Prod (`docker-compose.prod.yml:16, 68, 99`) pulls prebuilt images and mounts only `./data` and `./pdfs`, so shared code would have to be baked into each image at build time. There is no `.dockerignore`. `run_tests.sh` tests inside containers, so `tests/` ships in the images (`listener/Dockerfile:11`).

## What I did not check

- I did not run any tests or containers, so the host-run failure of the out-of-range test is inferred, not confirmed.
- `digest/main.py` beyond the snapshot keys (lines 107-111) and `digest/tests/test_per_subscriber_flow.py`.
- `subscriptions/main.py` beyond the token routes, and the subscriptions test fixtures in detail.
- The HTML templates other than the one `reply.txt` line.
- The Caddyfile, `tools/send_test_reply.py` and `deploy.sh`.
- Whether Mailsac actually returns the digest's own outgoing mail (which decides whether the missing self-filter matters).
- How the translator service handles the shared config.
