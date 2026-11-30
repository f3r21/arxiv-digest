# Revisión de stack y SOTA

Fecha: 2026-11-17

## Veredicto

- **Lo más urgente no es cambiar de stack, sino corregir bugs baratos que hoy ponen en riesgo el envío diario.** uvicorn no confía en Caddy (`subscriptions/Dockerfile:14`), así que todos los visitantes comparten un único bucket de rate limit: 5/h por defecto, 10/h en `.env.prod.example:68`. A eso se suma que no hay tope de confirmaciones por destinatario. Con ambos problemas, un bot puede agotar la cuota de Resend (100/día, compartida con el digest y las respuestas) y bombardear la casilla de una víctima. La solución son dos cambios que deben salir juntos (#1 y #2), sin dependencias nuevas.
- **El digest ve solo ~18% de lo que arXiv anuncia cada día.** La consulta trae los 200 papers más recientes por `submittedDate` sobre la unión de categorías (`digest/main.py:39`, `digest/arxiv_client.py:77-81`), y medido en vivo eso fue 200 de 1096 new+cross. Pasar a feeds RSS por categoría (#16) es la mayor mejora de calidad de salida. Además trae gratis la fecha de anuncio y la licencia de cada paper.
- **Adjuntar PDFs con licencia no exclusiva de arXiv viola los Terms of Use de la API.** Son ~40-60% de los papers según la categoría. Además nada limita el tamaño total de una respuesta. Hay que guardar la licencia (#13), adjuntar solo papers CC y mandar enlace para el resto (#14), y fijar un presupuesto de tamaño (#7). Si se busca lo mínimo y conforme desde ya, se pueden mandar enlaces para todo.
- **La política de privacidad promete cosas que el código no hace.** Promete "reply STOP/DELETE", "purged within 24h" y "no IP stored", y nombra a Brevo como proveedor. En realidad la baja es un soft delete eterno, sí se guardan IPs y el proveedor es Resend. Hay que hacer que la baja borre de verdad (#4), reescribir la política (#12) y aplicar retención en código (#34). Todo es esfuerzo S.
- **La traducción con MyMemory tiene un techo de 2-3 suscriptores.** El límite es de 50k caracteres/día, y en prod puede ser de 5k si `MYMEMORY_EMAIL` está vacío. Claude Haiku 5.5, con thinking desactivado, cuesta ~US$1/mes a 100 papers/día (#17). Con eso se habilitan los TLDR en español (#19) y se puede eliminar el contenedor translator (#40).
- **Hay deuda de seguridad en el stack web.** FastAPI 0.115.5 limita Starlette a <0.42, y tanto Starlette como python-multipart tienen advisories High de DoS en rutas que la app usa: formularios urlencoded y StaticFiles. La actualización es un PR de esfuerzo M cuyo trabajo real son las 18 llamadas a `TemplateResponse` (#15). Conviene hacerlo con CI ya funcionando (#18).
- **La operación es frágil.** Los backups hacen tar del archivo WAL en vivo, tragan los errores y no hay copia fuera de la VM. Las alertas quedan en verde aunque fallen todos los envíos. No hay CI ni rollback, porque se despliega siempre `:latest`. Todo se arregla con stdlib y los planes gratuitos que ya se usan (#9, #10, #18, #21).
- **Lo que no conviene cambiar:** FastAPI, SQLite en WAL, Caddy, `schedule`, la VM E2.1.Micro y la arquitectura sin código compartido. Se evaluaron y descartaron Postgres, Litestream, Ampere A1, workspace/paquete común, captchas de terceros y embeddings locales. Python 3.14 vale la pena, pero después de la actualización de dependencias (#44).

## Prioridades

Estado: *confirmada*; *debilitada* (se usa la versión corregida por los revisores); *en disputa* (un revisor la confirma y otro la refuta). Esfuerzo: S (horas a un día) / M (varios días).

| # | Recomendación | Tipo | Impacto | Esfuerzo | Impacto en RAM/cuotas | Verificación |
|---|---|---|---|---|---|---|
| 1 | `FORWARDED_ALLOW_IPS` en subscriptions (`*` o el CIDR de la red `internal`). Sale junto con #2 | fix | alta | S | 0 RAM. El límite por IP pasa a ser real | confirmada (detalle corregido: prod usa 10/h) |
| 2 | Presupuesto de confirmaciones: tope global diario (reset 00:00 UTC) + 1 cada 24 h y 3 cada 7 días por destinatario (email con HMAC) + enlace firmado "no fui yo" | fix | alta | S | Las confirmaciones no pueden pasar de N de los 100/día de Resend | confirmada |
| 3 | `GET /unsubscribe` sin efectos: página de confirmación con un form POST. El one-click RFC 8058 sigue igual | fix | alta | S | 0 | confirmada |
| 4 | Baja = borrado real (`purge_subscriber` en las 5 tablas). Quitar las promesas STOP/DELETE/"purged in 24h" de `privacy.html`, `terms.html`, `form.html` y `unsubscribed.html:26` | fix | alta | S | La DB se achica | confirmada |
| 5 | Bajar el polling de Mailsac (`POLL_INTERVAL_S` ≈ 1800-2400) | fix | alta | S | Mailsac pasa de ~4320 a ~1080-1440 ops/mes (tope 1500) | debilitada |
| 6 | Topes de respuestas PDF: por suscriptor/día y global (100 − suscriptores − margen, reset 00:00 UTC). Un error SMTP es terminal | fix | alta | S | Las respuestas no pueden comerse la cuota del digest | debilitada |
| 7 | Presupuesto total de adjuntos (~20 MB crudos) y el resto como enlaces. Un 5xx permanente marca el mensaje como procesado | fix | alta | S | El pico del listener queda en ~50 MB, muy dentro de 150M | debilitada |
| 8 | Digest: primero enviar, después guardar snapshot + seen en el mismo bloque `_conn` | fix | alta | S | 0 | debilitada (sin header de idempotencia) |
| 9 | Backups: snapshot con `sqlite3.backup` corriendo como root, `integrity_check`, sin `\|\| true`, ping a healthchecks, copia fuera de la VM, `SUBSCRIPTIONS_SECRET` en un gestor de contraseñas | fix | alta | S (la parte off-VM es M) | 0 RAM. 1 check de healthchecks | debilitada (requiere sudo) |
| 10 | Alertas reales: `/fail` del digest cuando fallan envíos, heartbeat del listener (los backends tienen que propagar errores), UptimeRobot sobre `/health` | mejora | alta | S | 2 checks de healthchecks + 1 monitor de UptimeRobot | debilitada |
| 11 | `/subscribe` responde HTML: PRG 303 a `/subscribe/sent`, errores re-renderizados y página 429 en HTML | fix | alta | S | 0 | confirmada |
| 12 | Reescribir `privacy.html` según Ley 29733 art. 18 / GDPR art. 13 (responsable con nombre y domicilio, encargados, transferencias, retención, derechos) | fix | alta | S | 0 | debilitada |
| 13 | Guardar la licencia de cada paper (RSS `dc:rights` u OAI `GetRecord`) dentro de `papers_json` | feature | alta | S | Despreciable | confirmada |
| 14 | Gate de licencia: adjuntar solo CC y mandar enlace `arxiv.org/pdf` para no exclusiva o desconocida. Paso intermedio posible: enlaces para todo | fix | alta | M (S si son solo enlaces) | Bajan descargas, RAM del listener y bytes en Resend | confirmada |
| 15 | Actualizar el stack web: convertir antes las 18 `TemplateResponse`, después fastapi 0.163.x + `starlette>=1.3.1` fijado explícitamente + `python-multipart>=0.0.31` + uvicorn 0.54 + jinja2 3.1.6 + `requests>=2.33` + httpx 0.28.1 + slowapi 0.1.10. Caddy `request_body max_size` | fix | alta | M | ~Neutro. Medir `docker stats` (opentelemetry-api pasa a ser obligatorio) | confirmada |
| 16 | Fuente arXiv: RSS por categoría, solo `new`+`cross`, en secuencia con 3 s entre pedidos | migración | alta | M | Igual número de pedidos (caché CDN). El archivo crece a ~2 MB/día | confirmada |
| 17 | Traducción con Claude Haiku 5.5 (thinking desactivado, una llamada por paper o lotes chicos, fallback a inglés) | migración | alta | M | Elimina el techo de 50k caracteres/día. ~US$1/mes a 100 papers/día | confirmada |
| 18 | CI en GitHub Actions: ruff + pytest en host por servicio + pip-audit, acciones fijadas por SHA | mejora | alta | M | 0 en la VM. Gratis (repo público) | confirmada |
| 19 | TLDR en español de 1-2 frases por paper con el mismo LLM, cacheado por `arxiv_id` (depende de #17) | feature | alta | M | ~US$1-3/mes con RSS | debilitada |
| 20 | Fijar dependencias transitivas: `requirements.in` → `requirements.txt` con hashes (`uv pip compile --generate-hashes --python-version 3.11 --python-platform x86_64-unknown-linux-gnu`) + `requirements-dev.txt` fijado | migración | media | S | 0 | debilitada |
| 21 | Tag de imagen con el git SHA además de `:latest`, `${IMAGE_TAG:-latest}` en el compose de prod, `.dockerignore` para subscriptions | mejora | media | S | 0 | debilitada |
| 22 | Tests de contrato de tokens (golden vectors en los 3 servicios), fail-fast sin secreto en digest/listener, `max_age` para los tokens de manage | fix | media | S | 0 | debilitada (rotación diferida) |
| 23 | Fetch de arXiv con `requests` (timeout, status, `Retry-After`). ElementTree es opcional | refactor | media | S | Hasta −35 MB de pico si se elimina feedparser | debilitada |
| 24 | Feed vacío sin error = "sin anuncio": ping ok y archivo indexado por fecha de anuncio | fix | media | S | Ahorra envíos en fin de semana | debilitada |
| 25 | Un solo reintento diferido (~60 min, vía `schedule`) antes de hacer ping `/fail` | mejora | media | S | 0 | debilitada |
| 26 | Catch-up al arrancar si hoy no se envió el digest (comparando en hora local) | fix | media | S | 1 SELECT | confirmada |
| 27 | Ordenar por relevancia antes de truncar (keywords distintas, peso al título, recencia como desempate), mostrar el conteo real de omitidos, matching por palabra que tolere plurales | fix | media | S | 0 | debilitada |
| 28 | Quitar el `mailto:` de `List-Unsubscribe` y verificar que el DKIM `h=` cubra ambos headers | fix | media | S | 0 | confirmada |
| 29 | `subscribe` como `def` síncrono (threadpool) | fix | media | S | 0 | debilitada |
| 30 | Honeypot + timestamp de render firmado con itsdangerous | mejora | media | S | Cada bot descartado ahorra un envío | confirmada |
| 31 | `check_deliverability=True` con `caching_resolver`, `test_environment` solo en dev, lista `disposable-email-domains` | mejora | media | S | ~64 kB. Protege el umbral de rebote del 4% | confirmada |
| 32 | Caddy: `encode` (zstd+gzip), `script-src 'self'`, quitar `preload` del HSTS, `/static` versionado e immutable | mejora | media | S | Despreciable | confirmada |
| 33 | Logs sin emails (usar id en digest y listener), formato `%(asctime)s %(name)s %(message)s`, `ip_mask` en Caddy | fix | media | S | 0 | confirmada / debilitada |
| 34 | Retención: expirar `pending_confirmations` según `CONFIRM_TTL_HOURS`, podar `subscriber_seen_papers` a 30 días, dejar de guardar IPs que nadie lee | fix | media | S | La DB se achica | debilitada |
| 35 | Alerta de cuota basada en fallos de envío (no en `sent_count==0`). Corregir la capacidad en DEPLOY.md (~80-90 suscriptores, no 150) | mejora | media | S | 0 | debilitada |
| 36 | Atribución CC en la respuesta: autores, licencia + URI, enlace abs | fix | media | S | 0 | confirmada |
| 37 | Agradecimiento a arXiv + disclaimer de no afiliación en los footers. Brevo → Resend en `terms.html` | fix | media | S | 0 | confirmada |
| 38 | Prompt científico (no traducir siglas ni nombres, LaTeX intacto, abstract entero) + post-checks con fallback | mejora | media | S | Despreciable | confirmada |
| 39 | Traducir una sola vez por corrida el conjunto deduplicado, antes del loop, con deadline global. Dict de la corrida, sin cachear fallos | mejora | media | S | Menos llamadas | debilitada |
| 40 | Plegar translator dentro de digest. Alternativa: bajar su límite y quitar el `depends_on` | cambio de stack | media | S | −120M de límite / −60M de reserva (el total pasa de 570M a 450M) | confirmada (traducción) / debilitada (infra) |
| 41 | Quitar el DDL de `digest/subscriber_repo.py` para que subscriptions sea el único dueño del esquema | refactor | media | S | 0 | debilitada |
| 42 | Reply key firmada en `Reply-To` (`+<sub>-<issue>-<mac>`), además del match de From. Antes, probar si Mailsac conserva el +tag | fix | media | S | 0 | debilitada |
| 43 | Verificar que el inbox de Mailsac sea privado, con guard al arranque (`GET /api/addresses/{inbox}`) | fix | media | S | 1 op por reinicio | confirmada |
| 44 | `python:3.14-slim-trixie` en las 4 imágenes (después de #15; pyyaml 6.0.3 o eliminarlo) | migración | media | S | ~Neutro (medir) | confirmada |
| 45 | ruff con un único `ruff.toml` en la raíz, versión fijada (0.17.5) | mejora | media | S | 0 | debilitada |
| 46 | Configuración `[tool.pytest]` por servicio y tests fuera de las imágenes solo cuando `run_tests.sh` deje de ejecutarse dentro de los contenedores | refactor | media | S | 0 | confirmada |
| 47 | Dependabot: pip (o uv) por servicio, docker y github-actions, agrupado y con cooldown | mejora | media | S | 0 | debilitada |
| 48 | DMARC `p=none` en el subdominio emisor como paso obligatorio de DEPLOY | mejora | media | S | 0 | debilitada |
| 49 | Inscribir el banco de datos en el RNPDP y comunicar el flujo transfronterizo (si el responsable vive en Perú) | fix | media | S | 0 (trámite gratuito) | debilitada |
| 50 | Formato compacto: top 3 completos y el resto en una línea con TLDR. Default 8 solo para altas nuevas | mejora | media | S | 0 | debilitada |
| 51 | Enlaces `mailto` por paper (sin "pedir todos") + el listener valida el issue del asunto | feature | media | S | Puede aumentar los envíos de PDF | debilitada |
| 52 | Accesibilidad: fieldset/legend, `#form-status` en lugar de `alert()`, un solo control de cap | mejora | media | S | 0 | debilitada |
| 53 | `Resend-Idempotency-Key: reply/{inbound_msg_id}` en el listener | mejora | media | S | Evita duplicados | debilitada |
| 54 | Seguir en E2.1.Micro. Ubuntu 22.04: Ubuntu Pro o reconstruir antes de mayo de 2027 | migración | media | S | 0 | debilitada |
| 55 | Archivo: resúmenes cacheados por mtime en subscriptions, sitemap con `lastmod`, Atom válido, `Cache-Control` | optimización | media | M | Baja CPU y RAM transitoria | confirmada |
| 56 | Contenedores non-root (mismo UID en los 3 que comparten la DB, `chown` de `-wal/-shm`), `cap_drop`, `no-new-privileges`, digest fijo de la imagen base. Grype en CI es opcional | mejora | media | M | 0 | confirmada / debilitada |
| 57 | Fixtures de parseo (RSS, Atom, feed vacío, API), normalizador de IDs, fallback de PDF con https. Prerrequisito de #16 | mejora | baja | S | 0 | confirmada |
| 58 | `DELETE ... RETURNING` en `pop_pending`, `RETURNING id` en el upsert, listener con `mode=ro` | mejora | baja | S | 0 | debilitada |
| 59 | Mailpit v1.33.0 en lugar de MailHog (solo dev) | cambio de stack | baja | S | Imagen ~10x menor (dev) | confirmada |
| 60 | User-Agent identificable al descargar PDFs | fix | baja | S | 0 | debilitada |
| 61 | Registrar pedidos de PDF (fase 1) en la DB del listener, con borrado al darse de baja | feature | baja | S | KB | debilitada |
| 62 | JSON-LD `ScholarlyArticle` con `sameAs` apuntando a arXiv | mejora | baja | S | 0 | confirmada |
| 63 | Nota de alcance GDPR (probablemente fuera del art. 3(2), sin representante art. 27) | mejora | baja | S | 0 | confirmada |
| 64 | Chequeo `Sec-Fetch-Site`/`Origin` solo en `POST /subscribe` (opcional) | mejora | baja | S | 0 | debilitada |
| 65 | Pyrefly 1.x en modo `basic` por servicio (opcional) | mejora | baja | S | 0 | debilitada |
| 66 | Alertas de excepciones no manejadas vía handler que hace POST a healthchecks `/fail` (en lugar de Sentry) | mejora | baja | S | 0 | debilitada |
| 67 | Reemplazar slowapi por conteo en SQLite (opcional, evita la duda de compatibilidad con Starlette 1.x) | refactor | baja | S | −dependencia | debilitada |
| 68 | Webhook de rebotes y quejas de Resend (diferida hasta que crezca la lista) | feature | baja | S-M | 1 endpoint gratuito | debilitada |
| 69 | Resend Receiving en lugar de Mailsac (solo si la latencia importa más que el margen de envío) | migración | baja | S-M | Cada respuesta cuesta 2 de los 100/día | debilitada |
| 70 | Cadencia semanal (diferida hasta #16 y #27 y hasta que haya demanda) | feature | baja | M | Baja el total mensual de Resend | debilitada |
| 71 | ALTCHA self-hosted, documentada como escalada (no construirla ahora) | feature | baja | M | 34 kB de JS | debilitada |
| 72 | Runner de migraciones con `PRAGMA user_version` (cuando llegue el primer cambio real de esquema) | refactor | baja | S | 0 | debilitada |
| 73 | Re-ranking TF-IDF con historial de pedidos (fase 2, cuando haya ≥10 pedidos por usuario) | feature | baja | M | Pocos MB | debilitada |
| 74 | Paquete `common` / uv workspace para tokens y SMTP | refactor | baja | M | 0 | en disputa (se recomienda #22 en su lugar) |
| 75 | Azure Translator F0 como opción a costo cero | migración | baja | S | 2M caracteres/mes (~1,33x MyMemory) | en disputa |
| 76 | Validar la salida de MyMemory si se mantiene | fix | baja | S | 0 | en disputa (solo vale "no cachear fallbacks") |
| 77 | Hooks locales con prek | mejora | baja | S | 0 | en disputa |

## Por dimensión

### 1. Runtime de Python, empaquetado, imágenes y código compartido

**Hoy**
- Las 4 imágenes usan `FROM python:3.11-slim` (línea 1 de cada Dockerfile). El tag ya resuelve a Debian trixie (3.11.18) sin que nadie lo haya decidido.
- Los `requirements.txt` fijan solo las dependencias directas (`subscriptions/requirements.txt:1-7`, `translator/requirements.txt:1-3`). Starlette, h11, urllib3 y pydantic se resuelven a lo más nuevo el día del build. `tools/run_tests.sh:9,16,23` instala pytest y httpx sin fijar versión dentro de contenedores parecidos a prod.
- Los contenedores corren como root, sin `USER`. digest, listener y subscriptions copian `tests/` (`digest/Dockerfile:10`, `listener/Dockerfile:11`, `subscriptions/Dockerfile:12`). translator ya excluye los tests en su `.dockerignore`, y subscriptions no tiene `.dockerignore`. `tools/build_and_push.sh:55` publica solo `:latest`.
- Las sales de los tokens están copiadas en `subscriptions/tokens.py:14-16`, `digest/unsubscribe_tokens.py:20`, `digest/manage_tokens.py:19` y `listener/tokens.py:18,25`, y ningún test verifica que coincidan.
- `subscriptions/Dockerfile:14` arranca uvicorn sin `--forwarded-allow-ips` (ver la dimensión 2).

**SOTA (2026-11)**
- Python 3.14 está en bugfix hasta 2030-10. 3.11 pasa a security-only hasta 2027-10, y 3.15 salió el 2026-10-09 (todavía muy nuevo).
- Las versiones 3.14.0-3.14.4 traían un GC incremental que se revirtió en 3.14.5. El tag flotante hoy está en 3.14.10.
- uv 0.13.9 cubre lock, Docker multi-stage, workspaces y `uv audit` (preview). Para quien mantiene solo, la versión liviana es `uv pip compile --generate-hashes`.
- Todas las extensiones C ya publican wheels cp314, salvo pyyaml 6.0.2 (sí las tiene 6.0.3).

**Recomendación**
- Usar el lock liviano con hashes y sin cambiar el layout (#20). La migración completa a pyproject + uv.lock + multi-stage es opcional.
- Publicar tags por SHA y agregar `.dockerignore` a subscriptions (#21).
- Hacer el paso a non-root como migración aparte y probada (#56).
- Python 3.14-slim-trixie después de la actualización de dependencias (#44), eliminando pyyaml junto con el código muerto de `filters.yml`.
- Para el código copiado, usar tests de contrato con golden vectors (#22), no un workspace (#74, en disputa).

**Riesgos**
- Si el UID non-root no coincide con el dueño de `data/`, se rompen las escrituras WAL. Hay que hacer `chown` también de `-wal` y `-shm`, y usar el mismo UID en los 3 servicios.
- Si se quita `COPY tests` antes de cambiar `run_tests.sh`, se rompe el flujo de tests documentado.
- El resolver de uv no es universal por defecto, así que hay que pasar `--python-platform`.

**Fuentes**
- https://devguide.python.org/versions/ (2026-11-17)
- https://docs.python.org/3/whatsnew/3.14.html (2026)
- https://hub.docker.com/_/python (2026-11-17)
- https://pypi.org/pypi/pyyaml/6.0.2/json (2026-11-17)
- https://docs.astral.sh/uv/guides/integration/docker/ (2026-11-17)
- https://docs.astral.sh/uv/reference/cli/ (2026-11-17)
- https://docs.astral.sh/uv/concepts/projects/workspaces/ (2026-11-17)

### 2. Capa web: subscriptions y Caddy

**Hoy**
- Rate limit: `subscriptions/main.py:54` usa `Limiter(key_func=get_remote_address)`, `:301` aplica `SUBSCRIBE_RATE_PER_HOUR` y `:309` registra la IP. Como uvicorn no confía en Caddy, todo eso ve la IP de Caddy: el límite es global y `subscribe_attempts`/`pending_confirmations` guardan la IP del proxy.
- Respuestas de `/subscribe`: `form.html:223` es un POST sin JS, `main.py:338-341` devuelve un JSON 202 y los errores también son JSON (`main.py:292,296,315,320,336`, 429 en `:72-77`). El usuario termina viendo un blob JSON.
- Baja: `main.py:398-411` da de baja en un GET, y los scanners de enlaces pueden disparar ese GET.
- Templates: hay 18 llamadas `TemplateResponse("name", ctx)` (p. ej. `main.py:203`).
- Caddy: `caddy/Caddyfile:11` tiene solo `encode gzip`, `:21` tiene HSTS con `preload` (inválido en un subdominio FreeDNS) y `:30` permite `script-src 'unsafe-inline'` aunque no hay JS inline. No hay límite de body.
- Archivo: `main.py:568-580` parsea todos los JSON de ediciones en cada request. El sitemap no tiene `lastmod` (`:168-188`) y el Atom no tiene `<author>` (`:627-638`).

**SOTA**
- Starlette 1.x (1.10.0) corrige el DoS por urlencoded (fix en 1.3.1) y el de Range en StaticFiles (fix en 0.49.1).
- python-multipart 0.0.31+ corrige 8 CVE distintos.
- uvicorn 0.32.1 ya acepta CIDR en `FORWARDED_ALLOW_IPS`.
- Para formularios sin JS, PRG con 303 sigue siendo el patrón estándar. RFC 8058 pide un paso de confirmación en GET.
- Google ignora `changefreq` y `priority` y sí usa `lastmod`.

**Recomendación**
- #1: `FORWARDED_ALLOW_IPS`. `*` es defendible porque subscriptions no publica puertos (`docker-compose.prod.yml:15-38`). Fijar el CIDR es más estricto.
- #15: actualización del stack.
- #11: respuestas HTML con PRG.
- #3: confirmación en GET.
- #32: endurecimiento de Caddy, más `request_body { max_size 64KB }` dentro de #15.
- #55: archivo y SEO, preferiblemente con caché en subscriptions y no con un `index.json` escrito por digest. Ese archivo inflaría `list_categories` y crearía un contrato nuevo entre servicios.
- #52: accesibilidad.
- #64 (CSRF) es opcional y solo para `/subscribe`.
- El límite por email va en #2. Reemplazar slowapi (#67) es opcional.

**Riesgos**
- Los riesgos de autoescape y de semántica de form-models que se habían planteado no aplican (ver el apéndice). El único trabajo forzado son las 18 `TemplateResponse`.
- La compatibilidad de slowapi con Starlette 1.x no está verificada, así que hay que probar el camino del rate limit.
- Si el límite de body es demasiado bajo, rompe `/manage` con muchas categorías: probar con 20 categorías y 30 keywords.

**Fuentes**
- https://raw.githubusercontent.com/Kludex/uvicorn/main/docs/settings.md (2026-11-17)
- https://uvicorn.dev/settings/ (2026-11-17)
- https://raw.githubusercontent.com/laurentS/slowapi/master/slowapi/util.py (2026-11-17)
- https://github.com/Kludex/starlette/security/advisories/GHSA-7f5h-v6xp-fcq8 (2025-10-28)
- https://github.com/Kludex/starlette/security/advisories/GHSA-82w8-qh3p-5jfq (2026-06-12)
- https://api.github.com/repos/Kludex/python-multipart/security-advisories (2024-11-30 a 2026-06-04)
- https://starlette.dev/release-notes/ (2026-02-23)
- https://github.com/fastapi/fastapi/releases (2026-10-19 / 2026-11-13)
- https://api.osv.dev/v1/query (consultado el 2026-11-17)
- https://www.rfc-editor.org/rfc/rfc8058.html (2017-01)
- https://caddyserver.com/docs/caddyfile/directives/encode (2026-11-17)
- https://caddyserver.com/docs/caddyfile/directives/request_body (2026-11-17)
- https://developer.mozilla.org/en-US/docs/Web/HTTP/Guides/Caching (2026-08-14)
- https://developers.google.com/search/docs/crawling-indexing/sitemaps/build-sitemap (2026-11-17)
- https://www.rfc-editor.org/rfc/rfc4287.html (2005-12)
- https://www.w3.org/WAI/tutorials/forms/grouping/ (2026-03-27)
- https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html (2026-11-17)

### 3. Capa de datos (SQLite multi-proceso, migraciones, backups)

**Hoy**
- `tools/backup_local.sh:20-23` hace `tar` del `.db` en vivo sin el `-wal`, con `2>/dev/null || true`, y `:30` siempre imprime "done". No hay copia fuera de la VM (`RUNBOOK.md:220`: "pendiente OAuth"). La restauración (`RUNBOOK.md:207-212`) no borra `-wal`/`-shm`.
- `digest/main.py:229-237` guarda el snapshot, luego envía y luego marca como visto, cada paso en su propia conexión. Si el envío falla, la próxima respuesta mapea contra papers que el usuario nunca recibió.
- `digest/subscriber_repo.py:44-70` vuelve a declarar tablas sin las FK que tiene `subscriptions/db.py:65-79`.
- `pop_pending` (`db.py:228-243`) hace SELECT y después DELETE por separado. El listener abre la DB en modo escritura (`listener/subscriber_repo.py:24`).
- `subscribe_attempts` es un log de IP + email que nadie lee y nadie poda. Los pending sin confirmar nunca se borran.

**SOTA**
- Para copiar un SQLite en WAL de forma consistente se usa la API de backup de la stdlib o `VACUUM INTO`.
- `DELETE ... RETURNING` (SQLite ≥3.35; trixie trae 3.46.1).
- `PRAGMA user_version` para migraciones sin dependencias.
- Litestream 0.5.18 está maduro, pero recomienda un solo writer y agrega un proceso permanente.

**Recomendación**
- #9: backups. Correr como root, porque los contenedores escriben la DB como root.
- #8: orden del envío, como un solo bloque `_conn`. No hace falta `BEGIN IMMEDIATE` ni el header de idempotencia.
- #41: quitar el DDL de digest ahora. El runner `user_version` (#72) queda para cuando haya un cambio real.
- #58: `RETURNING` y listener en modo `ro`, manteniendo el `isolation_level` por defecto y `synchronous=FULL`.
- #34: retención.

**Riesgos**
- El snapshot hecho desde el host como usuario `ubuntu` falla por los permisos de `-shm`.
- La rama off-VM con Drive necesita OAuth, cuyos tokens expiran si el proyecto de Google queda en modo "testing". El ping de healthchecks lo detecta.
- La cascada por FK hoy nunca se dispara, porque solo hay soft delete. Con el borrado real (#4) se usan DELETE explícitos.

**Fuentes**
- https://www.sqlite.org/wal.html (2026-08-25)
- https://www.sqlite.org/howtocorrupt.html (2026-04-13)
- https://docs.python.org/3.11/library/sqlite3.html (2026-11-17)
- https://www.sqlite.org/lang_vacuum.html (2025-07-12)
- https://www.sqlite.org/lang_transaction.html (2026-02-18)
- https://www.sqlite.org/pragma.html (2026-11-17)
- https://www.sqlite.org/lang_altertable.html (2026-10-05)
- https://www.sqlite.org/stricttables.html (2025-06-12)
- https://packages.debian.org/trixie/libsqlite3-0 (2026-11-17)
- https://litestream.io/tips/ (2026-11-17)
- https://resend.com/docs/dashboard/emails/idempotency-keys (2026-11-17)

### 4. Correo saliente y entrante

**Hoy**
- Respuestas con PDF: `listener/reply_parser.py:62-75` acepta hasta 10 números, `listener/pdf_downloader.py:13` limita a 10 MB por PDF sin tope total y `listener/email_sender.py:82-89` mete todo en memoria. Si el envío falla, el mensaje se reintenta y se descargan los PDFs de nuevo en cada poll (`listener/main.py:60-71`).
- Mailsac: con `POLL_INTERVAL_S=600` (DEPLOY.md:229) son ~4320 llamadas/mes contra un tope de 1500.
- `digest/email_sender.py:96-100` publica un `mailto:` hacia un buzón que no existe, con el id secuencial en claro.
- `run_digest` hace ping "ok" aunque fallen todos los envíos (`digest/main.py:241-253`). DEPLOY.md habla de "~150 suscriptores" con 100/día.
- DMARC figura como "opcional" (DEPLOY.md:157-158), y el dominio padre de FreeDNS no tiene DMARC ni está en la PSL.
- En dev, MailHog `latest` es de 2020.

**SOTA**
- Resend: 40 MB por email ya codificado en base64, 100/día y 3000/mes en el plan Free (los mensajes recibidos también cuentan), header `Resend-Idempotency-Key` por SMTP.
- Gmail exige DMARC solo a remitentes masivos, pero `p=none` es higiene barata.
- Mailpit 1.33 reemplaza a MailHog.

**Recomendación**
- #7: presupuesto de tamaño de los adjuntos.
- #5: polling más espaciado. Resend Receiving (#69) es un trade-off, no una ganancia limpia.
- #28: quitar el `mailto`.
- #48: DMARC. Ojo con `rua` hacia otro dominio, que requiere un registro de autorización según RFC 7489.
- #35: alerta por fallos de envío.
- #53: idempotencia solo en el listener.
- #59: Mailpit.
- El webhook de rebotes (#68) se difiere: el doble opt-in, la supresión de Resend y la caché del traductor ya cubren casi todo.

**Riesgos**
- El límite de recepción de Outlook.com no está confirmado, así que conviene un presupuesto conservador.
- Cómo responde por SMTP un key reutilizado con otro payload no está documentado.
- La sugerencia de In-Reply-To requiere exponer el Message-ID del mensaje entrante, y `InboxBackend` no lo expone.

**Fuentes**
- https://resend.com/docs/dashboard/emails/attachments (2026-11-17)
- https://resend.com/docs/send-with-smtp (2026-11-17)
- https://resend.com/docs/dashboard/emails/idempotency-keys (2026-11-17)
- https://resend.com/pricing (2026-11-17)
- https://resend.com/docs/api-reference/rate-limit (2026-11-17)
- https://resend.com/docs/dashboard/receiving/introduction (2026-11-17)
- https://resend.com/docs/api-reference/emails/list-received-emails (2026-11-17)
- https://resend.com/docs/dashboard/webhooks/event-types (2026-11-17)
- https://docs.svix.com/receiving/verifying-payloads/how-manual (2026-11-17)
- https://mailsac.com/pricing (2026-11-17)
- https://www.rfc-editor.org/rfc/rfc8058.html (2017-01)
- https://senders.yahooinc.com/best-practices/ (2026)
- https://docs.aws.amazon.com/ses/latest/dg/header-fields.html (2026-11-17)
- https://support.google.com/a/answer/81126?hl=en (2026)
- https://www.spamresource.com/2025/11/google-warns-sender-requirements.html (2025-11-06)
- https://www.brevo.com/free-smtp-server (2026-02-03, solo por fuentes de terceros)
- https://hub.docker.com/v2/repositories/axllent/mailpit/tags (2026-11-17)
- https://hub.docker.com/v2/repositories/mailhog/mailhog/tags (2026-11-17)

### 5. Ingesta de arXiv

**Hoy**
- Hay una sola consulta: unión de categorías, `sortBy=submittedDate`, `max_results=200` (`digest/arxiv_client.py:77-81`, `digest/main.py:39,204`). Medido el 2026-11-17 con cs.LG+cs.AI+cs.CL+cs.CV: 200 de 1096 papers new+cross (18%), con sesgo hacia los que se enviaron tarde.
- `feedparser.parse(url)` no tiene timeout (http.py:171) y el código solo mira `bozo`, aunque feedparser sí expone `status` y `headers`.
- El job corre todos los días, incluso cuando arXiv no anuncia: ediciones duplicadas en fin de semana y, con RSS, falsos `/fail`.
- El ID de papers antiguos se trunca (`arxiv_client.py:89-90`) y el fallback de PDF usa `http` (`:93`).

**SOTA**
- `rss.arxiv.org/rss/{cat}` es la lista canónica de lo anunciado cada día, con `announce_type` y `dc:rights`. Está detrás de una CDN (varnish, max-age hasta la medianoche ET).
- En 2026 la API de export sufre 429 y 503 (hilos de may-oct en el grupo de la API).
- El ToU fija 1 pedido cada 3 s, también para RSS y OAI-PMH.

**Recomendación**
- #16: RSS por categoría. Un solo URL multi-categoría queda limitado a 2000 ítems.
- Antes, #57 (fixtures) y #23 (fetch con `requests`).
- #24: feed vacío y fecha de anuncio. La columna `announce_date UNIQUE` es opcional y tendría que aceptar un override manual.
- #25: reintento diferido. El fallback a la API de export es opcional, porque devuelve la muestra sesgada.

**Riesgos**
- RSS no trae la fecha de envío, así que `published[:10]` en `archive_edition.html:72` pasa a significar fecha de anuncio.
- Si el job se cae un día, esos papers se pierden.
- `dc:creator` viene en un solo string separado por comas.
- El archivo crece a ~0,7 GB/año para una unión de ML. Queda decidir si se incluyen los cross-lists.

**Fuentes**
- https://info.arxiv.org/help/rss.html (2026-11-17)
- https://info.arxiv.org/help/rss_specifications.html (ejemplos de 2024, confirmados en vivo)
- https://rss.arxiv.org/rss/cs.LG+cs.AI+cs.CL+cs.CV (2026-11-17)
- https://export.arxiv.org/api/query?search_query=cat:cs.LG+OR+cat:cs.AI+OR+cat:cs.CL+OR+cat:cs.CV&sortBy=submittedDate&sortOrder=descending&max_results=200 (2026-11-17)
- https://info.arxiv.org/help/availability.html (2026-11-17)
- https://rss.arxiv.org/atom/cs.OS (2026-11-17)
- https://info.arxiv.org/help/api/tou.html (2026-11-17)
- https://groups.google.com/a/arxiv.org/g/api/c/5psYl1JgZjg (2026-05-14)
- https://groups.google.com/a/arxiv.org/g/api (2026-09/10)
- https://groups.google.com/a/arxiv.org/g/api/c/-WpHNxbaxU0 (2025-11-07)
- https://github.com/kurtmckee/feedparser/blob/develop/CHANGELOG.rst (2026-07-30)
- https://docs.python.org/3.11/library/xml.html (2026-11-17)
- https://info.arxiv.org/help/api/user-manual.html (2026-11-17)

### 6. Traducción EN→ES

**Hoy**
- `translator/main.py:18-20` usa MyMemory con chunks de 450 caracteres y el parámetro `de` (50k caracteres/día). `.env.prod.example:84` deja `MYMEMORY_EMAIL` vacío, así que prod podría estar limitado a 5k/día.
- Con `max_papers` por defecto en 15 (`subscriptions/db.py:47`), 2-3 suscriptores con categorías disjuntas agotan la cuota y todo pasa a llegar en inglés sin aviso.
- Hay una llamada por suscriptor dentro del loop (`digest/main.py:220-229`). El timeout del cliente es de 5 s y el del servidor de 10 s por chunk, así que el mismo paper puede llegar en idiomas distintos el mismo día.
- El contenedor translator (límite 120M) existe para un solo llamador al día.

**SOTA**
- En WMT24 EN→ES, los LLM grandes superan a la NMT comercial.
- Claude Haiku 5.5 cuesta US$0,10/US$0,50 por MTok. Gemini 2.5 Flash-Lite es una alternativa equivalente.
- Existen precedentes de resúmenes diarios con LLM (daily-arXiv-ai-enhanced, `ai_summary` de Hugging Face).

**Recomendación**
- #17: Haiku 5.5 con thinking desactivado explícitamente (por defecto es adaptativo y se factura como output), SDK fijado (`anthropic==2.4.0`) y fallback a inglés.
- #38: prompt con reglas para terminología y LaTeX y post-checks, aplicados solo a los abstracts.
- #39: traducir una vez por corrida.
- #40: plegar el translator dentro de digest. Antes hay que medir el RSS de digest con el SDK importado (+30-50 MB estimados) y decidir si el README como "proyecto de curso con 6 contenedores" todavía pesa. Si pesa, alcanza con bajar el límite del translator y quitar el `depends_on`.
- Escalar a la clase Sonnet solo si Haiku falla en una revisión manual de ~20 abstracts. Costaría ~US$19/mes, no <US$10.

**Riesgos**
- Agrega una dependencia paga (requiere tarjeta).
- La calidad en abstracts científicos no está medida.
- El SDK trae `httpx2`, `jiter` y `opentelemetry-api`.
- Batching de 10 papers acopla los fallos de parseo entre sí. Una llamada por paper es más simple.

**Fuentes**
- https://mymemory.translated.net/doc/usagelimits.php (2026-11-17)
- https://mymemory.translated.net/doc/spec.php (2026-11-17)
- https://mymemory.translated.net/terms-and-conditions (2026-11-17)
- https://platform.claude.com/docs/en/about-claude/pricing (2026-11-17)
- https://aistudio.google.com/docs/pricing (2026-11-17)
- https://pypi.org/pypi/anthropic/json (2026-11-17)
- https://aclanthology.org/2024.wmt-1.1.pdf (2024-11, obsoleto)
- https://aclanthology.org/2025.wmt-1.22.pdf (2025-11)
- https://arxiv.org/html/2502.17882v2 (2025-09-04)
- https://aclanthology.org/2026.eamt-1.49.pdf (2026, ES→EN, evidencia débil)
- https://learn.microsoft.com/azure/ai-services/translator/service-limits (2026-08-11)
- https://azure.microsoft.com/en-us/pricing/details/translator/ (2026-11-17)

### 7. Infraestructura, procesos, deploy y observabilidad

**Hoy**
- Solo el digest hace ping a healthchecks. Los healthchecks son `test -f /tmp/alive` (`docker-compose.prod.yml:83,112`), que queda verdadero para siempre.
- El listener se traga las excepciones, y `mailsac.py:45-50` devuelve `[]` cuando hay error.
- No hay CI. El build se hace en la laptop y se publica `:latest`.
- `schedule` no tiene persistencia: si el contenedor se reinicia después de `DIGEST_HOUR`, ese día no sale el digest.
- Todos los servicios loguean con el prefijo fijo `INIT:` y emails completos.
- Los límites de memoria suman 570M contra el comentario de "≤500 MB". El uso en idle es de ~155 MB, así que la RAM no es la restricción.

**SOTA**
- healthchecks.io acepta `/fail` con body y `rid`.
- UptimeRobot gratis permite uso comercial (2026).
- GitHub Actions y GHCR son gratis para repos públicos.
- Oracle redujo A1 a 2 OCPU/12 GB el 2026-06-15.
- Ubuntu 22.04 termina el soporte estándar alrededor de mayo de 2027.

**Recomendación**
- #9: backups, incluyendo `.env.prod` en un gestor y `chmod 600`.
- #10: alertas. Primero hay que hacer que los backends del inbox propaguen sus errores.
- #18 + #21: CI y tags por SHA. Mantener Docker Hub con un PAT y el deploy manual.
- #26: catch-up al arrancar.
- #33: logs.
- #54: quedarse en E2 y planificar el SO.
- #66 en lugar de Sentry.

**Riesgos**
- Un grace demasiado corto en el heartbeat genera falsas alarmas.
- El healthcheck por frescura de `/tmp/alive` tiene que tolerar la duración de `run_digest`.
- Ambas shapes de VM corren riesgo de recuperación por inactividad. Lo mitigan los backups fuera de la VM.

**Fuentes**
- https://healthchecks.io/docs/http_api/ (2026-11-17)
- https://healthchecks.io/pricing/ (2026-11-17)
- https://help.uptimerobot.com/en/articles/11604710-who-should-use-uptimerobot-s-free-plan (2026-09-28)
- https://github.com/moby/moby/issues/49161 (2026-11-17)
- https://docs.github.com/en/billing/concepts/product-billing/github-actions (2026-11-17)
- https://docs.github.com/en/billing/concepts/product-billing/github-packages (2026-11-17)
- https://docs.github.com/en/actions/tutorials/publish-packages/publish-docker-images (2026-11-17)
- https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm (2026)
- https://infoq.com/news/2026/07/oracle-cloud-free-tier-limits/ (2026-07-03)
- https://linuxiac.com/oracle-quietly-cuts-free-tier-ampere-a1-resources-in-half/ (2026-06-14)
- https://ubuntu.com/security/esm (2026-11-17)
- https://schedule.readthedocs.io/en/stable/ (2020, posiblemente obsoleto)
- https://www.freedesktop.org/software/systemd/man/latest/systemd.timer.html (2026-11-17)
- https://docs.docker.com/engine/logging/drivers/local/ (2026-11-17)
- https://sentry.io/pricing/ (2026-11-17)
- https://github.com/getsentry/sentry-python/issues/4841 (2026-11-17)

### 8. Calidad de código, tests y seguridad

**Hoy**
- Los pins tienen ~21 advisories únicos: python-multipart 0.0.12, Starlette 0.41.x, jinja2 3.1.4 (sandbox, no aplica), requests 2.32.3 y h11 0.14 (poco relevante con httptools).
- No hay linter, ni type checker, ni CI.
- Hay 66 tests y translator no tiene ninguno.
- Las copias de tokens no se testean entre sí. digest y listener emiten `#unsubscribe-disabled` en `List-Unsubscribe` cuando falta el secreto (`digest/unsubscribe_tokens.py:18-19`).
- Los tokens de manage no tienen `max_age`.

**SOTA**
- ruff 0.16+ habilita 413 reglas por defecto. Está en 0.17.5 y hay que fijar la versión.
- Pyrefly 1.4.1 es estable. ty 0.0.105 sigue en beta.
- pip-audit 2.10.1 soporta `--require-hashes`.
- Después del ataque a trivy-action (marzo 2026), la recomendación es fijar las acciones por SHA completo.
- pytest 9 soporta `[tool.pytest]` nativo.
- itsdangerous 2.2.0 rota claves con una lista ordenada de la más vieja a la más nueva.

**Recomendación**
- #15: subir versiones, en dos commits: primero `TemplateResponse`, después los bumps.
- #18: CI.
- #20 + #47: lock y Dependabot. Dependabot para pip con archivos generados por uv no está verificado, así que conviene probarlo o refrescar el lock a mano.
- #45: ruff.
- #22: tokens. Agregar el secreto dummy en `listener/tests/conftest.py`.
- #46: pytest. Un `filterwarnings=error` sobre Starlette solo después de convertir las `TemplateResponse`.
- #56: hardening de contenedores.
- #65 es opcional.

**Riesgos**
- pip-audit falla hasta que salgan los bumps.
- El primer `ruff format` produce un diff grande: registrarlo en `.git-blame-ignore-revs`.
- El `max_age` en manage invalida los enlaces viejos, y eso es intencional.

**Fuentes**
- https://api.osv.dev/v1/querybatch (2026-11-17)
- https://api.osv.dev/v1/vulns/GHSA-82w8-qh3p-5jfq (2026-06-15)
- https://api.osv.dev/v1/vulns/GHSA-5rvq-cxj2-64vf (2026-06-15)
- https://raw.githubusercontent.com/Kludex/starlette/main/docs/release-notes.md (2026-02-23)
- https://pypi.org/pypi/fastapi/0.115.5/json (2026-11-17)
- https://www.aquasec.com/blog/trivy-supply-chain-attack-what-you-need-to-know/ (2026-03-22/04-01)
- https://pypi.org/project/pip-audit/ (2026-06-10)
- https://docs.github.com/en/code-security/reference/supply-chain-security/dependabot-options-reference (2026-11-17)
- https://docs.github.com/en/code-security/dependabot/ecosystems-supported-by-dependabot/supported-ecosystems-and-repositories (2026-11-17)
- https://github.blog/changelog/2025-03-13-dependabot-version-updates-now-support-uv-in-general-availability/ (2025-03-13)
- https://astral.sh/blog/ruff-v0.16.0 (2026-07-23)
- https://docs.astral.sh/ruff/configuration/ (2026-11-17)
- https://simonwillison.net/2026/Jul/25/ruff/ (2026-07-25)
- https://pyrefly.org/blog/v1.0/ (2026-05-12)
- https://github.com/astral-sh/ty (2026-11-17)
- https://pydevtools.com/blog/mypy-2-0-parallel-type-checking/ (2026-05)
- https://docs.pytest.org/en/stable/reference/customize.html (2026-11-17)
- https://itsdangerous.palletsprojects.com/en/stable/concepts/ (2026-11-17)
- https://raw.githubusercontent.com/pallets/itsdangerous/2.2.0/src/itsdangerous/signer.py (2024-04-16)
- https://api.github.com/repos/anchore/grype/releases/latest (2026-11-16)
- https://pypi.org/pypi/httpx/json (2024-12-06)
- https://github.com/pydantic/httpx2 (2026-11)

### 9. Producto y funcionalidades

**Hoy**
- Se trunca en orden de arXiv (`digest/main.py:183-188`). "Editor's Pick" es simplemente `papers[0]`.
- `email_sender.py:74` fija `omitted: 0`, así que el corte es silencioso.
- Cada email trae los abstracts completos: 15 papers son ~45 minutos de lectura estimada.
- Los pedidos de PDF no se guardan en ningún lado.
- Pedir un PDF exige escribir números a mano.

**SOTA**
- arxiv-sanity-lite y Scholar Inbox hacen ranking por contenido. En el ablation de Scholar Inbox, TF-IDF le gana a GTE-Large.
- Hugging Face Daily Papers usa `ai_summary`.
- RFC 6068 permite `mailto` con `body` prellenado.

**Recomendación**
- #27: ranking simple. IDF es opcional. Para suscriptores sin keywords el cambio es solo el conteo de omitidos.
- #19 + #50: TLDR y formato compacto.
- #51: `mailto` por paper. El listener tiene que validar el issue, porque hoy mapea contra el snapshot más reciente y devolvería PDFs equivocados desde emails viejos.
- #61: registro de pedidos (solo la fase 1).
- #70 y #73 se difieren.

**Riesgos**
- El matching por palabra completa cambia resultados para usuarios existentes (plurales, guiones).
- Hay riesgo de TLDRs alucinados: mantener el título, el enlace y la etiqueta "resumen generado automáticamente".
- Más pedidos implican más uso de la cuota de Resend (ver #6).

**Fuentes**
- https://github.com/karpathy/arxiv-sanity-lite (sin fecha, posiblemente obsoleto)
- https://arxiv.org/html/2504.08385v2 (2025-06)
- https://github.com/xhluca/bm25s (2026-11-17)
- https://www.rfc-editor.org/rfc/rfc6068 (2010-10)
- https://github.com/dw-dengwei/daily-arXiv-ai-enhanced (2026-11-17)
- https://huggingface.co/api/daily_papers?limit=2 (2026-11-17)
- https://resend.com/pricing (2026-11-17)

### 10. Privacidad: política vs. tratamiento real (Ley 29733 / GDPR)

**Hoy**
- `privacy.html:48-49`, `terms.html:37` y `form.html:220,369,402` prometen STOP/DELETE por respuesta, y `unsubscribed.html:26` dice "purged within 24 hours". No existe ningún handler para eso.
- La baja es un soft delete (`subscriptions/db.py:162-168`), y el único DELETE del código está en `pop_pending`.
- `privacy.html:30` dice que no se guarda la IP, pero `db.py:61,90` sí la guardan y Caddy la loguea.
- Se nombra a Brevo (`:40`) cuando en realidad se usa Resend. Falta el app.js que llama a la API de GitHub.
- No figuran el responsable, la base legal, las transferencias ni la retención. La fecha de la política es `{{ today_label }}`, que cambia todos los días.
- No hay inscripción en el RNPDP.

**SOTA**
- Reglamento DS 016-2024-JUS (vigente desde el 2025-03-31): deber de informar (art. 18 Ley, art. 6.1 Reglamento), plazo de 10 días para los derechos (art. 69.3), inscripción gratuita con aprobación automática (arts. 42, 43.3, 45) y comunicación del flujo transfronterizo (art. 21.2).
- GDPR arts. 13 y 17. EDPB 3/2018 sobre alcance territorial.

**Recomendación**
- #4: borrado real al darse de baja, junto con #3 para que un prefetch no borre a nadie.
- #12: política con nombre real, domicilio y banco de datos. Mailsac se describe como alojado en AWS/Cloudflare, con su propia retención.
- #34: retención aplicada en código.
- #33: logs.
- #1 hace que las columnas de IP pasen a guardar datos reales. Por eso hay que dejar de guardarlas o hashearlas con retención corta en el mismo despliegue.
- #49: RNPDP. Justificar la transferencia por consentimiento (art. 15.7), no por la excepción contractual.
- #63: nota de alcance GDPR.

**Riesgos**
- El registro del RNPDP es público y muestra el nombre del titular.
- Esto no es asesoría legal. La consulta a la ANPD (art. 21.1) es gratuita.

**Fuentes**
- https://cdn.www.gob.pe/uploads/document/file/9231033/7575393-compendio_proteccion_datos_personales.pdf (2025-12)
- https://iapp.org/news/a/se-publica-el-nuevo-reglamento-de-protecci-n-de-datos-personales-en-per- (2025-01-08)
- https://www.gob.pe/8060-inscribir-banco-de-datos-en-el-registro-nacional-de-proteccion-de-datos-personales (2026-11-17, solo snippet)
- https://gdpr-info.eu/art-13-gdpr/, https://gdpr-info.eu/art-17-gdpr/, https://gdpr-info.eu/art-27-gdpr/, https://gdpr-info.eu/art-28-gdpr/ (texto de 2016)
- https://www.edpb.europa.eu/system/files/documents/files/file1/edpb_guidelines_3_2018_territorial_scope_after_public_consultation_en_1.pdf (2019-11-12)
- https://resend.com/docs/dashboard/webhooks/how-to-store-webhooks-data (2026-11-17)
- https://resend.com/legal/dpa (2025-12-31)
- https://docs.mailsac.com/en/latest/about/privacy_policy.html (2026-10-13)
- https://caddyserver.com/docs/caddyfile/directives/log (2026-11-17)

### 11. Licencias: redistribución de PDFs y archivo público traducido

**Hoy**
- El listener descarga y adjunta todo PDF que se le pida (`listener/main.py:60-70`, `pdf_downloader.py:43-51`, `email_sender.py:82-88`) y no guarda licencias. La API Atom tampoco las devuelve.
- Muestra RSS del 2026-11-17: licencia no exclusiva en el 39% de cs.LG, el 63% de math.AP y el 39% de astro-ph.CO.
- La respuesta no incluye autores ni licencia (`reply.txt:8-11`, `reply.html:31-41`).
- No hay agradecimiento a arXiv ni disclaimer de no afiliación, y el hostname contiene "arxiv".
- El archivo público publica abstracts en inglés (`digest/main.py:212-214`).

**SOTA**
- El ToU de la API prohíbe almacenar y servir e-prints sin permiso o licencia que lo autorice.
- La licencia no exclusiva solo otorga derechos a arXiv.
- Los metadatos (título, autores, abstract) son CC0.
- La licencia se obtiene de `dc:rights` en RSS o de `<license>` en OAI-PMH.

**Recomendación**
- #13: guardar la licencia en `papers_json`, sin DDL.
- #14: gate de licencia. Las variantes NC aplican porque el servicio es gratis y sin anuncios. Agrupar CC por familia sin importar la versión. El caso "sin licencia" se trata como no exclusiva.
- #36: atribución CC.
- #7: tamaño de adjuntos.
- #37: agradecimiento y disclaimer.
- #60: User-Agent en la descarga de PDFs.
- #62: JSON-LD. El archivo traducido está permitido.

**Riesgos**
- La experiencia queda mixta (algunos papers adjuntos y otros como enlace) y hay que explicarlo.
- Un tier pago futuro rompería la excepción NC.
- El CC0 de los abstracts es condicional: mostrar un extracto con atribución mantiene el riesgo bajo.

**Fuentes**
- https://info.arxiv.org/help/api/tou.html (2026-11-17)
- https://arxiv.org/licenses/nonexclusive-distrib/1.0/license.html (2026-11-17)
- https://info.arxiv.org/help/license/index.html (2026-11-17)
- https://info.arxiv.org/help/license/reuse.html (2026-11-17)
- https://info.arxiv.org/help/bulk_data.html (2026-11-17)
- https://info.arxiv.org/help/oa/index.html (2025-03, verificado en vivo)
- https://oaipmh.arxiv.org/oai?verb=GetRecord&identifier=oai:arXiv.org:2405.10234&metadataPrefix=arXiv (2026-11-17)
- https://rss.arxiv.org/rss/cs.DL (2026-11-17)
- https://rss.arxiv.org/rss/cs.LG (2026-11-17)
- https://creativecommons.org/licenses/by-nc-nd/4.0/legalcode.en (2013)
- https://info.arxiv.org/help/policies/submission_agreement.html (2026-11-17)
- https://info.arxiv.org/help/api/index.html (2026-11-17)
- https://info.arxiv.org/brand/brand-guidelines.html (2026-11-17)
- https://info.arxiv.org/help/robots.html (2026-11-17)
- https://resend.com/docs/api-reference/emails/send-email (2026-11-17)

### 12. Autenticación de respuestas entrantes (From falsificado)

**Hoy**
- La identidad se basa solo en el From (`listener/main.py:33-34`), con un `Reply-To` estático (`digest/email_sender.py:89-90`).
- Mailsac no expone veredictos SPF/DKIM/DMARC.
- El listener no tiene límites de envío, la deduplicación es por id del inbox y los mensajes que quedan trabados se vuelven a pedir en cada poll.
- DEPLOY.md:183-184 dice "reservar" el inbox, pero nada verifica que sea privado. Los inboxes públicos de Mailsac los puede leer cualquiera.

**SOTA**
- Reply keys en la dirección, como hacen GitLab y Discourse (key más el chequeo de From).
- Resend Receiving entrega veredictos de autenticación que el remitente no puede falsificar, pero cada correo recibido consume la cuota compartida.

**Recomendación**
- #6: topes de envío primero, porque protegen el digest.
- #43: verificar que el inbox sea privado (tratar también un 401 como error).
- #42: reply key con HMAC hex en minúscula, después de una prueba real del +tag con Mailsac. Ante un issue o key inválido, avisar al suscriptor registrado en lugar de descartar en silencio.
- STOP/DELETE no se implementan por correo: el borrado va por #4. Mailsac → Resend (#69) no se hace solo por la autenticación.

**Riesgos**
- No se sabe si Mailsac conserva el +tag en un inbox reservado (la spec y la doc se contradicen).
- Los clientes que responden al From en lugar del Reply-To quedan afuera.

**Fuentes**
- https://docs.mailsac.com/en/latest/services/mailredirect.html (2026-11-17)
- https://blog.mailsac.com/plus-addressing-is-supported-by-all-mailsac-inboxes/ (2022-01-16, posiblemente obsoleto)
- https://mailsac.com/openapi.json (v1.0.9, 2026-11-17)
- https://docs.gitlab.com/administration/incoming_email/ (2026-11-17)
- https://meta.discourse.org/t/reply-key-email-address-check-not-working-replies-by-email/104507 (2018-12-18)
- https://resend.com/docs/knowledge-base/account-quotas-and-limits (2026-11-17)
- https://mailsac.com/pricing (2026-11-17)
- https://docs.mailsac.com/en/latest/services/private_addresses/private_addresses.html (2026-11-17)
- https://resend.com/docs/api-reference/emails/retrieve-received-email (2026-11-17)
- https://resend.com/docs/dashboard/receiving/custom-domains (2026-11-17)
- https://gdpr-info.eu/art-12-gdpr/ (2016)
- https://www.rfc-editor.org/rfc/rfc8058.html (2017-01)

### 13. Altas de bots y bombardeo de suscripciones vía doble opt-in

**Hoy**
- Cada POST válido a `/subscribe` envía una confirmación sin tope por destinatario (`main.py:300-336`; `db.py:209-225` deduplica por token, no por email).
- El techo efectivo es el bucket global de slowapi: 120 a 240 confirmaciones/día según el valor de prod, más que los 100/día de Resend.
- `validate_email(..., check_deliverability=False, test_environment=True)` corre también en prod (`main.py:288-290`), y la lista de desechables tiene 3 dominios.
- El handler es `async def` pero hace SMTP bloqueante (`email_outbound.py:33`, timeout de 15 s) en un único proceso de uvicorn.

**SOTA**
- Defensa en capas: tope de envíos (la única garantía real), honeypot más timestamp firmado, verificación MX, lista de desechables mantenida y PoW self-hosted (ALTCHA) como escalada.
- Spamhaus recomienda CAPTCHA más COI (2016, posiblemente obsoleto). Aquí se descartan los captchas de terceros por privacidad.

**Recomendación**
- #2 junto con #1. Arreglar #1 solo, sin #2, deja que un atacante con varias IPs envíe más.
- Luego #29 (`def` síncrono), después #31 (MX), y #30 (honeypot).
- #71 queda solo documentado.
- Para conciliar con privacidad: el tope por email vive en `confirmation_sends` (con HMAC). El límite por IP sigue en memoria. Las IPs que nadie lee se dejan de persistir (#34).

**Riesgos**
- Durante una inundación, el presupuesto global también bloquea altas reales ese día. Es intencional: el digest tiene prioridad.
- Un honeypot puede ser llenado por el autocompletado del navegador.
- El token de render se puede reutilizar durante 2 h si no se guarda el nonce.
- Si el resolver DNS falla, se debe permitir el alta y dejar que actúe el presupuesto.

**Fuentes**
- https://resend.com/docs/knowledge-base/account-quotas-and-limits (2026-11-17)
- https://www.spamhaus.org/news/article/734/subscription-bombing-coi-captcha-and-the-next-generation-of-mail-bombs (2016-09-16, posiblemente obsoleto)
- https://www.digitalapplied.com/blog/form-bot-defense-honeypot-first-playbook (2026-08-13)
- https://pypi.org/project/altcha/ (2026-11-17)
- https://github.com/altcha-org/altcha (2026-11-17)
- https://github.com/altcha-org/altcha/releases (2026)
- https://github.com/JoshData/python-email-validator (2026-11-17)
- https://pypi.org/project/disposable-email-domains/ (2026-11-16)
- https://github.com/disposable-email-domains/disposable-email-domains (2026-11-17)
- https://uvicorn.dev/settings/ (2026-11-17)
- https://www.cloudflare.com/turnstile-privacy-policy/ (2025-06-18)

## Opciones descartadas

| Dimensión | Opción | Por qué se descarta |
|---|---|---|
| Runtime | Distroless python3-debian13 | Atado a Python 3.13 del sistema. Sin shell, lo que rompe `test -f /tmp/alive` y los `exec sh -c` |
| Runtime | Chainguard/Wolfi | El tier gratuito solo ofrece `latest`, sin streams de versión |
| Runtime | Docker Hardened Images | Requiere login en dhi.io y comparte el problema de healthcheck de distroless. Se puede revisar más adelante |
| Runtime | `python:*-alpine` | musl, ahorro chico, sin beneficio en RAM |
| Runtime | ARM64 / multi-arch | La VM es AMD E2.1.Micro y duplicaría el tiempo de build |
| Runtime | Python 3.15 ahora | Salió el 2026-10-09. Faltan wheels y parches |
| Runtime | Free-threaded 3.14t / JIT | La carga es I/O-bound y suma riesgo de memoria |
| Runtime | Renovate | Necesita instalar una app y más configuración. Dependabot alcanza para ~15 dependencias |
| Runtime | Poetry / PDM / pip-tools | uv cubre todo en un binario y `uv pip compile` reemplaza a pip-tools |
| Runtime | `additional_contexts` de Compose + path deps | Deja 4 lockfiles y el workspace tampoco se adopta |
| Web | granian / hypercorn | No hay mediciones confiables en single-worker. uvicorn está mantenido |
| Web | Litestar / Starlette pura | Reescritura sin necesidad. La actualización de FastAPI trae los fixes |
| Web | HTMX / Alpine | El problema real son las respuestas JSON, y eso se arregla con PRG |
| Web | Módulo rate_limit de Caddy | Requiere xcaddy, es un repo no oficial y no persiste el estado |
| Web | Mantener slowapi solo arreglando la key | Contadores en memoria y sin tope por email. Igual se acepta como mínimo (ver #67) |
| Web | Tokens CSRF sincronizadores | No hay cookies ni sesión |
| Web | CSP con nonce | No hay script inline que proteger |
| Web | Caché de respuestas en proceso | Gasta RAM y crea un problema de invalidación |
| Web | Partir el sitemap en un índice ya | No hace falta hasta ~50.000 URLs |
| Datos | Litestream | Hay dos writers, un proceso permanente y cuota de requests en OCI. Un RPO de 24 h es aceptable |
| Datos | LiteFS | Requiere FUSE y está en beta. Resuelve un escenario multi-nodo que no existe |
| Datos | PostgreSQL 18 | `shared_buffers` de 128 MB casi llena el límite de un contenedor |
| Datos | Alembic | Arrastra SQLAlchemy y Mako. En SQLite exige el mismo baile de 12 pasos |
| Datos | yoyo-migrations | Última release de 2024 y agrega dependencias |
| Datos | sqlite-utils + sqlite-migrate | Versión 0.2 y varias dependencias |
| Datos | sqlite3_rsync | Requiere el CLI 3.50+ y su beneficio no aplica a pocos MB |
| Datos | OCI Object Storage como único backup off-VM | Misma cuenta que la VM |
| Datos | `synchronous=NORMAL` | Pierde durabilidad a cambio de nada en este volumen |
| Datos | Paquete común para `_conn` | Obliga a cambiar el contexto de build. Cada copia son ~10 líneas |
| Datos | Volumen con nombre | En Linux el bind mount funciona igual con WAL |
| Datos | `PRAGMA optimize` / ANALYZE | Sin ganancia medible en tablas tan chicas |
| Datos | Outbox transaccional | Sobreingeniería para un batch diario |
| Correo | API HTTP / SDK de Resend | SMTP ya cubre headers e idempotencia, y el batch no admite adjuntos |
| Correo | Webhook `email.received` | Igual requiere un GET por correo y un endpoint público |
| Correo | Cloudflare Email Routing | Requiere que la zona esté en Cloudflare, imposible con FreeDNS |
| Correo | Postmark inbound | Solo desde US$16,50/mes |
| Correo | SendGrid Inbound Parse | Se terminó el plan gratuito (2025-05-27) |
| Correo | ForwardEmail | Requiere MX y configuración pública en TXT |
| Correo | Webhooks de Mailsac | Siguen consumiendo ops y necesitan un endpoint público |
| Correo | IMAP IDLE contra Gmail | Más piezas móviles que el polling |
| Correo | Mandar solo enlaces siempre | Los adjuntos son el núcleo del producto. Se aceptan como interino legal (#14) |
| arXiv | Semantic Scholar TLDR | Los papers del día 0 no están indexados |
| arXiv | OpenAlex | Mismo problema de frescura y medición por presupuesto |
| arXiv | OAI-PMH como fuente diaria | El datestamp no es la fecha de anuncio, tiene 503s y requiere paginación |
| arXiv | Subir `max_results` a 2000 | Sigue ordenando por envío, el payload pasa de 5 MB y provoca 500/429 |
| arXiv | Ventana por `submittedDate` | No coincide con el anuncio y pega al origen throttled |
| arXiv | Un solo RSS multi-categoría | Tope de 2000 resultados |
| arXiv | Wrapper `arxiv` 4.1.0 | Misma API throttled y agrega lxml |
| arXiv | defusedxml / lxml | defusedxml está estancado. Expat ≥2.4.1 ya alcanza |
| arXiv | Scraping de `/list/{cat}/new` | Frágil, y RSS da lo mismo |
| Traducción | LibreTranslate self-hosted | Necesita 1,5-2 GB |
| Traducción | DeepL Free | 500k caracteres/mes, menos que MyMemory |
| Traducción | Google Cloud Translation | 500k caracteres/mes gratis y 10-30x más caro por paper |
| Traducción | Amazon Translate | El tier gratuito dura 12 meses |
| Traducción | Gemini free tier como motor principal | Límites inestables y no publicados |
| Traducción | Message Batches API | Hasta 24 h de latencia para ahorrar ~US$0,01/día |
| Traducción | LLM local en la VM | No entra en 1 GB |
| Traducción | Cadena multi-motor | Sobreingeniería |
| Infra | Migrar ya a Ampere A1 | La RAM no limita y la cuota A1 se redujo a la mitad |
| Infra | Fusionar digest + listener + translator | Se pierde el aislamiento de fallos. Solo se pliega el translator |
| Infra | supercronic | No resuelve las ejecuciones perdidas |
| Infra | Timer systemd en el host | Saca el schedule de compose y rompe el contrato `/tmp/alive` |
| Infra | APScheduler | Pesado para un solo job |
| Infra | Deploy por SSH desde Actions | Exige guardar la clave de la VM en GitHub |
| Infra | Watchtower | Archivado el 2025-12-17 y elimina el control humano |
| Infra | Salir de Docker Hub por rate limits | No es una restricción real |
| Infra | GlitchTip | 256-512 MB más PostgreSQL |
| Infra | JSON logging + shipper | Sin caso de uso |
| Infra | Compose secrets / SOPS | El riesgo real es perder el secreto, no que lo lean |
| Infra | Sidecar autoheal | Requiere `docker.sock` y reiniciar no arregla los fallos que hay |
| Calidad | Bandit por separado | Las reglas `S` de ruff lo cubren casi todo |
| Calidad | Semgrep CE / Opengrep | Licencias y señal/ruido |
| Calidad | ty en CI | Beta, con diagnósticos inestables |
| Calidad | pytest-xdist | 66 tests en segundos |
| Calidad | Escáner en la VM | Consume RAM. Va en CI |
| Calidad | trivy-action fijado por tag | Tags secuestrados en marzo de 2026 |
| Calidad | Cambiar el digest de itsdangerous a SHA-256 | Invalida todos los enlaces y no aporta |
| Calidad | Umbral de cobertura | Primero conocer la línea base |
| Producto | Tracking de aperturas y clics | Apple MPP y scanners lo vuelven poco fiable, y contradice la postura de privacidad |
| Producto | Scoring por LLM por suscriptor × paper | El costo escala mal y no es determinista |
| Producto | Embeddings locales (model2vec) | numpy más el modelo en 100M de RAM |
| Producto | Embeddings por API | Agrega key, cuota y almacenamiento con ganancia marginal |
| Producto | SVM / LR con scikit-learn | Decenas de MB y feedback demasiado escaso |
| Producto | Recomendaciones de Semantic Scholar | Devuelve papers fuera del anuncio diario |
| Producto | Upvotes de HF Daily Papers | Solo cubre un subconjunto de ML |
| Producto | Papers with Code | El sitio fue retirado (2025-07-24) |
| Producto | Integrar alphaXiv / Scholar Inbox | Son productos, no APIs |
| Producto | bm25s | numpy para ~40 líneas de stdlib |
| Producto | Enlaces web firmados para pedir PDF | Endpoint nuevo y prefetch de scanners |
| Privacidad | STOP/DELETE por respuesta | El From no está autenticado |
| Privacidad | Soft delete con gracia de 30 días | Requiere un scheduler y no aporta nada |
| Privacidad | Representante UE (art. 27) | Costo anual sin targeting a la UE |
| Privacidad | Banner de cookies | No hay cookies |
| Privacidad | Resend inbound para reducir proveedores | Pertenece a la dimensión de correo |
| Privacidad | SQLCipher | La clave quedaría expuesta en la misma VM |
| Privacidad | Lista de supresión de emails borrados | Más datos retenidos sin propósito (salvo el enlace "no fui yo" de #2) |
| Licencias | Pedir permiso a arXiv | arXiv no puede otorgarlo |
| Licencias | Pedir permiso a cada autor | No escala |
| Licencias | Argumentar "uso personal" | Un quick hack contra el ToU |
| Licencias | Adjuntar todo con un disclaimer | No otorga derechos |
| Licencias | Proxy o hosting propio de PDFs | Sigue siendo "store and serve" |
| Licencias | Scraping de la página abs | Frágil y desaconsejado por robots |
| Licencias | ListRecords diario | Paginación innecesaria |
| Licencias | Fuentes OA alternativas | La licencia del paper es la misma |
| Respuestas | authheaders/dkimpy/pyspf | Librerías estancadas, PSL reemplazada por RFC 9989, SPF imposible de evaluar sin el envelope |
| Respuestas | Authentication-Results del remitente | Falsificable |
| Respuestas | Reply key sin chequeo de From | Un digest reenviado daría acceso |
| Respuestas | Confirmar cada pedido de PDF | Duplica el uso de Resend |
| Respuestas | Token de itsdangerous en el local-part | Mixed-case, se rompe si algún servidor normaliza a minúsculas |
| Respuestas | Otro proveedor solo por los veredictos | Más DNS y superficie |
| Bots | Cloudflare Turnstile | Tercero con fingerprinting, rompe la promesa de privacidad |
| Bots | reCAPTCHA / hCaptcha | Trackers con cookies |
| Bots | mCaptcha | Un servidor Rust más |
| Bots | Friendly Captcha | Tercero, de pago |
| Bots | Timing solo en el cliente | Falsificable |
| Bots | APIs de verificación de email | Otro encargado de datos y costo |
| Bots | Sondeo con `RCPT TO` | Riesgo de bloqueo de la IP |
| Bots | Segundo SMTP para confirmaciones | No aísla la reputación y duplica el DNS |
| Bots | Geo-bloqueo / reputación de IP | Audiencia global e IPs rotativas |
| Bots | Resend Pro (US$20/mes) | Los topes resuelven lo mismo gratis |

## Descartado tras verificación

Ningún hallazgo completo quedó refutado por ambos revisores. Lo que sí se descartó:

**Hallazgos con un revisor que refuta** (quedan como *en disputa* y no se recomiendan como trabajo activo):
- **Paquete `common` / uv workspace (#74).** Contradice la regla de no compartir código, obliga a mover el contexto de build a la raíz (donde están `.env`, `.env.prod` y `data/`) y no hay `.dockerignore` raíz. Los tests de contrato (#22) cubren el riesgo real.
- **Azure Translator F0 como "40x MyMemory" (#75).** Compara una cuota mensual con una diaria. Llevado a la misma escala es ~1,33x (2M/mes contra ~1,5M/mes), y además el tope mensual es peor.
- **Validar la salida de MyMemory con strings de warning y score de match (#76).** Esos campos no están verificados y `main.py:83` ya rechaza todo `status != 200`. Lo único que vale es no cachear los fallbacks a inglés, que ya figura como issue conocido.
- **Hooks con prek (#77).** Herramienta 0.x redundante con CI y la integración del editor.

**Afirmaciones corregidas dentro de hallazgos que sobreviven:**
- Riesgo de autoescape y de `email_confirm.txt` al pasar a Starlette 1.x: no aplica. 0.41 ya hace autoescape y los emails usan su propio `jinja2.Environment` (`email_outbound.py:23`).
- Cambio de semántica de form-models en FastAPI 0.149: no aplica, porque la app usa parámetros `Form()` individuales y no hay campos bool.
- "translator no tiene `.dockerignore`": falso. Ya existe y excluye `tests/`.
- "uv pip compile genera hashes universales por defecto": falso. Hay que pasar `--python-platform` o `--universal`.
- "feedparser no ve el status HTTP": falso. Lo expone en `result.status`, pero `arxiv_client.py` no lo lee.
- "`Resend-Idempotency-Key` deduplica reruns del digest": falso. `next_issue_number()` cambia el issue en cada corrida, y el payload distinto devuelve un 409 (no documentado vía SMTP).
- "25 MB de Gmail" como límite de recepción: es el límite de envío. La restricción que manda es la de 40 MB de Resend.
- "30 papers por respuesta" y rangos "1-30": `parse_reply` acepta como máximo 10 números sueltos.
- "`pdf_url` en http": los enlaces que trae Atom ya son https. Solo el fallback (`arxiv_client.py:93`) usa http.
- "El criterio de memoria vuelve A1 más recuperable": es al revés. Las condiciones de Oracle se combinan con AND, así que el criterio extra hace a A1 *más difícil* de clasificar como inactiva.
- "Sonnet por menos de US$10/mes": son ~US$18-19/mes a 100 papers/día.
- `aria-hidden` y `tabindex=-1` sobre el input de cap visible: es un antipatrón. Hay que dejar un solo control con nombre.
- "El digest pide 50 papers": son 200 (`ARXIV_MAX_RESULTS`).
- La columna de `subscribe_attempts` se llama `at`, no `created_at`.
- "Límite de 5/h en prod": `.env.prod.example:68` usa 10/h.
- La docstring sobre el propósito de la caché del translator no existe.
- Quitar `[standard]` de uvicorn: no ahorra RAM en runtime.

## Qué no se revisó

- **Estado de producción** (no hubo acceso a la VM): RSS real por contenedor, versiones transitivas dentro de las imágenes publicadas, región de Oracle, versión de SO y python3 del host, si el cron de backup corre, si se completó el OAuth de Drive, valores de `.env.prod` (`POLL_INTERVAL_S`, `MYMEMORY_EMAIL`, `EXPOSE_ADMIN`, TZ), si el inbox de Mailsac es privado, si las tablas del digest en prod tienen FK, tamaño real de la DB y número real de suscriptores, cuánto se solapan sus categorías y con qué frecuencia piden PDFs.
- **Mediciones:** consumo de memoria con FastAPI 0.163 + opentelemetry, con Python 3.14 y con el SDK de Anthropic en digest. Pico de feedparser dentro de un contenedor de 100M (se midió en el host). Volumen del anuncio de los lunes. Calidad de Haiku 5.5 en abstracts reales. Tiempos de PoW en dispositivos.
- **Compatibilidad sin probar:** slowapi con Starlette 1.x; altcha Python 2.3.0 con el widget 3.5.0; que Mailsac conserve el +tag en un inbox reservado; Dependabot con lockfiles de uv o workspaces; el changelog completo de FastAPI 0.116-0.137 (cambios en routers); las secciones "Removed" de Python 3.14 (solo se buscaron `utcnow`, `get_event_loop` y `cgi`).
- **Correo:** si el DKIM `h=` de Resend cubre `List-Unsubscribe`; si existe `_dmarc` en el subdominio emisor; nombres exactos de los campos de `GET /emails/receiving/{id}`; cómo responde Resend por SMTP a un idempotency key reutilizado; si los envíos suprimidos cuentan contra la cuota; límite de recepción de Outlook.com; precio S1 de Azure.
- **Legal:** esto no es asesoría legal. No se leyeron los formularios del SIPDP (HTTP 418), resoluciones de adecuación de la ANPD, valor de la UIT ni práctica sancionadora. Tampoco los términos de MyMemory sobre derechos de la traducción. La regla de incidentes de 48 h se leyó solo por sus umbrales.
- **Código fuera de alcance:** autenticación de `/admin/subscribers`, que hoy solo protege el flag `EXPOSE_ADMIN`. Auditoría completa de templates (contraste, jerarquía de headings). Seguridad del código del translator. `listener/db.py` más allá de su esquema. Valor SEO de páginas que duplican abstracts.

## Orden sugerido

**Etapa 1: contener riesgos (1-2 semanas, sin dependencias nuevas, cada cambio pasa por `run_tests.sh`)**
1. Verificar que el inbox de Mailsac sea privado (#43) y bajar el polling (#5).
2. Arreglar #2 y #1 en el **mismo despliegue**. El bucket global de hoy es el único freno: si se arregla #1 solo, un atacante con varias IPs puede enviar más.
3. #3 junto con #4. El GET con confirmación tiene que existir antes de que la baja borre de verdad. Corregir también los textos falsos (STOP/DELETE, "purged in 24h").
4. Protecciones de cuota del listener: #6, #7 y, como interino legal, **solo enlaces** para todos los PDFs (versión mínima de #14) hasta tener la licencia guardada.
5. #8 (orden del envío), #26 (catch-up), #9 (backups; el tramo off-VM puede ir al final de la etapa) y #10. Para #10, primero hacer que los backends del inbox propaguen sus errores.
6. Texto y cumplimiento: #12 (política), #37 (disclaimer), #28 (quitar `mailto`), #33 (logs), #34 (retención; decidir aquí si se deja de guardar IPs) y #48 (DMARC).

**Etapa 2: base de ingeniería (antes de cualquier migración)**
1. #18, CI mínima con ruff (#45) y pytest en host, junto con #46 y `requirements-dev.txt`. Va **antes** de las migraciones.
2. #22, tests de contrato de tokens. Esto resuelve la decisión de código compartido: no al paquete común (#74), sí a los golden vectors. Agregar fail-fast y `max_age`.
3. #20 (lock con hashes) y después #47 (Dependabot). Activar pip-audit en CI recién cuando salgan los bumps.
4. #21, tags por SHA, para tener rollback antes de los cambios grandes.
5. #15: primero convertir las 18 `TemplateResponse`, después los bumps. Recién entonces #11 (respuestas HTML, que también tocan templates), #29 (`def` síncrono), #31 (MX), #30 (honeypot) y #32 (Caddy).
6. #44 (Python 3.14), con el stack ya actualizado y pyyaml eliminado. #41 (quitar el DDL de digest).

**Etapa 3: calidad del producto**
1. #57 (fixtures) y #23 (fetch con `requests`), después #16 (RSS). Ya con RSS: #24 y #25.
2. #13, licencia desde `dc:rights` (gratis con RSS). Después #14 completo (adjuntar CC) y #36 (atribución).
3. #27 (ranking) y #35 (alerta de cuota).
4. #17 (LLM), con #38 y #39. Decidir #40 (plegar el translator o solo bajar su límite) según el encuadre del curso y el `docker stats`. Después #19 (TLDR), #50 (formato compacto) y #51 (`mailto` por paper, que requiere validar el issue en el listener).

**Etapa 4: endurecimiento y diferidos**
1. #56 (non-root, mismo UID, `chown` de `-wal/-shm`; ajustar el script de backup), #54 (Ubuntu 22.04 antes de mayo de 2027) y #49 (RNPDP, si corresponde).
2. #42 (reply key, tras la prueba del +tag), #53, #55 (archivo y SEO), #52 (a11y), #58, #59, #60, #61, #62 y #63.
3. Diferidos con gatillo explícito: #72 al primer cambio real de esquema. #68 cuando crezca la lista o aparezcan quejas. #71 si los logs del honeypot muestran fugas. #70 y #73 cuando haya datos y demanda. #69 solo si la latencia de respuesta importa más que el margen de envío.
