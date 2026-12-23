# The Daily Abstract

> *Your morning briefing of new research, in your inbox by 7am.*

Sistema multi-usuario que envía un digest diario de papers nuevos
de [arXiv](https://arxiv.org) a cada suscriptor con **sus propias categorías**
y keywords. Respondes el email con los números de los papers que te interesan
y el sistema te devuelve enlaces a esos PDFs.

Cualquiera se suscribe desde un formulario web (con double opt-in) y elige
entre todas las **155 categorías oficiales de arXiv** (cs.\*, math.\*,
stat.\*, etc.) o usa **presets curados** (Machine Learning, Distributed
Systems, Theory, NLP, Computer Vision, Security, Robotics).

- **Producto:** corrió de mayo a diciembre de 2026 en `https://arxivdaily.ignorelist.com` (Oracle Cloud
  Free Tier, AMD E2.1.Micro, 1 GB RAM). Hoy está apagado.
- **Repo:** open source, MIT, self-hosteable end-to-end gratis
- **Stack:** 5 contenedores Docker en dev / 4 en prod (FastAPI + Caddy + Jinja + SQLite),
  ~165 MB de RAM en idle
- **Identidad visual:** ver [`docs/DESIGN_BRIEF.md`](docs/DESIGN_BRIEF.md)
- Proyecto del curso **CS3P2 Cloud Computing** — caso de uso de Docker.

## Arquitectura

Cinco servicios en dev (`docker-compose.yml`; cuatro en prod sin `mailhog`):

```
            internet                       LAN docker
   +-----+   :80/:443    +---------+   +---------------+
   | www | ------------> |  caddy  |-->| subscriptions |  (FastAPI form +
   +-----+   HTTPS auto  +---------+   |  + SQLite DB  |   double opt-in)
                                       +---------------+
                                              ^   subscribers.db
                                              |
   arXiv RSS --HTTPS--->  +---------------+ --+
   (rss.arxiv.org/rss)    |    digest     | --> MyMemory (in-process + SQLite cache)
                          |  scheduler    |
                          +---------------+
                                |  SMTP
                                v
                         +-----------+
                         |  mailhog  |  (dev)   o   Resend (prod)
                         |  (buzon)  |
                         +-----------+
                                ^
                        +-----------+  <-- poll inbox API ---/
                        |  listener | --SMTP (PDF CC/CC0 o enlaces)-> sender real
                        +-----------+
```

- **subscriptions** — FastAPI con formulario de suscripción y endpoints
  `/subscribe`, `/confirm`, `/manage`, `/unsubscribe`. Es el único que escribe la tabla
  `subscribers` en `data/subscribers.db` (default `max_papers = 8` para nuevas
  altas; los suscriptores existentes conservan su valor). Manda email de
  confirmación firmado con token (válido 48 h).
- **caddy** — reverse proxy con HTTPS automático. En producción obtiene cert
  de Let's Encrypt; en dev (`SUBSCRIPTIONS_DOMAIN=localhost`) usa CA interno.
- **digest** — cada día lista los suscriptores activos, consulta los feeds
  RSS por categoría de arXiv (`https://rss.arxiv.org/rss/{cat}` con
  `requests` + `xml.etree.ElementTree`, delay de 3 s entre feeds, sin
  `feedparser`), deduplica por `arxiv_id`, aplica filtro + traducción
  in-process (`digest/translation.py` con caché SQLite WAL y *provider seam*
  hacia [MyMemory](https://mymemory.translated.net/doc/spec.php)) y envía un
  email por suscriptor con `List-Unsubscribe` personalizado.
- **listener** — hace polling al inbox configurado; cuando ve un reply,
  resuelve el `From` contra la tabla de suscriptores, busca el snapshot
  per-usuario y devuelve los papers pedidos: adjunta el PDF **solo** para
  papers con licencia Creative Commons / CC0 (topes: **10 MiB por PDF** y
  **20 MiB totales** por respuesta) y degrada a enlaces directos con
  atribución para el resto. Mensajes de senders desconocidos se descartan
  con log.
- **mailhog** — servidor SMTP de prueba con interfaz web; hace de buzón en
  dev. **No se expone a internet** (puertos sólo en `127.0.0.1`).

Todo el estado (suscriptores, papers vistos por suscriptor, snapshot del
último digest) vive en `./data/subscribers.db` (SQLite con WAL).

## Requisitos previos

- **Docker Desktop** instalado y corriendo.
  - Windows: Docker Desktop con backend WSL2 (recomendado).
  - macOS / Linux: Docker Desktop o Docker Engine + plugin compose.
- Verificar la instalación:

  ```bash
  docker version
  docker compose version
  ```

Los comandos `docker compose` de este README son **idénticos** en PowerShell
(Windows) y en bash/zsh (macOS/Linux).

## Configuración (`.env`)

Toda la config sensible (SMTP, inbox backend, categorías) vive en `.env`. La
primera vez:

```bash
cp .env.example .env
```

Los defaults apuntan a MailHog local: el stack funciona end-to-end sin tocar
nada más. Para enviar a tu correo real, ver [Modo live](#modo-live-brevo--mailsac).

## Levantar el stack

Antes de arrancar genera un `SUBSCRIPTIONS_SECRET` y ponlo en `.env`:

```bash
echo "SUBSCRIPTIONS_SECRET=$(openssl rand -hex 32)" >> .env
```

```bash
docker compose up -d --build
docker compose ps
```

Los 5 servicios en dev (`docker-compose.yml`, incluyendo `mailhog`; 4 en prod
con `docker-compose.prod.yml`) deben aparecer `healthy`/`running`. URLs útiles:

- Formulario de suscripción: `https://localhost` (cert autofirmado en dev;
  acepta el warning del navegador la primera vez).
- Buzón MailHog: `http://localhost:8025`.

## Suscribirse al digest

1. Abre `https://localhost/` en el navegador.
2. Pon tu email, busca/elige categorías arXiv (cs.\*, math.\*, etc.) y
   opcionalmente keywords.
3. En MailHog (`http://localhost:8025`) aparece el email de confirmación; haz
   click en el link.
4. Listo: ya estás en la tabla `subscribers`. El próximo digest lo recibes
   solo tú con tus categorías.

Para inspeccionar el estado:

```bash
sqlite3 data/subscribers.db 'select id,email,categories_json from subscribers'
```

## Disparar el digest manualmente

El digest está programado para las 07:00 (configurable con `DIGEST_HOUR`),
pero puedes dispararlo cuando quieras:

```bash
docker compose exec digest python -c "from main import run_digest; run_digest()"
```

Consulta los feeds RSS por categoría de arXiv (`https://rss.arxiv.org/rss/{cat}`,
3 s de delay entre categorías) con la unión de categorías de todos los
suscriptores activos y manda un email personalizado a cada uno.

## Probar el flujo de reply (digest -> PDFs)

Cada paper en el digest incluye un enlace `Pedir PDF (#N)` (`mailto:` con asunto
`Re: The Daily Abstract No. X` y el número en el cuerpo, visible cuando
`REPLY_TO` es válido). Cuando respondes el digest con números de paper, el
listener identifica al suscriptor por tu `From`, lee tu snapshot personal del
último digest (`get_last_digest_snapshot`), valida `No. X` (replies a ediciones
viejas se descartan silenciosamente con `WARN` sin consultar el cuerpo en
Mailsac ni gastar Resend; si el asunto omite `No. X`, usa el último snapshot),
adjunta el PDF para los papers con licencia Creative Commons / CC0 (topes:
10 MiB por PDF, 20 MiB totales por respuesta) y degrada a enlaces directos con
atribución para el resto.

### Opción A — desde la interfaz de MailHog

1. En `http://localhost:8025`, abre el digest dirigido a tu suscriptor (por
   ejemplo `a@local`).
2. Clic en **Reply**.
3. Asegúrate que `From: a@local` (el email con el que te suscribiste).
4. En el cuerpo escribe los números, por ejemplo: `quiero los papers 1, 3 y 5`.
5. **Send**. En ~30 s aparece un email `Re: ...` dirigido a `a@local` con los
   PDFs CC/CC0 adjuntos o los enlaces directos. Replies de senders no suscritos
   se descartan (revisa los logs del listener: `docker compose logs listener`).

### Opción B — con el helper `tools/send_test_reply.py`

Si tienes Python en tu máquina (el puerto 1025 está publicado por compose):

```bash
# Windows (PowerShell)
python tools\send_test_reply.py "1 3 5"

# macOS / Linux
python3 tools/send_test_reply.py "1 3 5"
```

Si **no** tienes Python en el host, córrelo dentro del contenedor listener:

```bash
docker compose cp tools/send_test_reply.py listener:/tmp/send_test_reply.py
docker compose exec listener python /tmp/send_test_reply.py "1 3 5"
```

El listener hace polling cada 30 s; espera ese tiempo y revisa MailHog.

## Traducción al español

El digest presenta un **Top 3** (`Editor's Pick` `#1` + `También hoy` `#2–#3`)
con abstract completo y **`#4+`** (`Más hoy`) en formato compacto con resumen
extractivo (`digest/summary.py`, hasta 220 caracteres de la oración que
matchea keyword o la primera oración). `digest/translation.py` traduce título y
abstract completo solo para el Top 3, y título + resumen extractivo para `#4+`
una sola vez por texto único (con caché persistente en
`data/translation_cache.db` y sin cachear fallos). Configuración en `.env`:

- **Subir cuota gratuita**: MyMemory da ~5000 chars/día por IP sin email, y
  ~50000 chars/día si configuras `MYMEMORY_EMAIL`:

  ```env
  TRANSLATOR_PROVIDER=mymemory
  MYMEMORY_EMAIL=tucorreo@example.com
  ```

- **Desactivar la traducción**: pon `TRANSLATOR_PROVIDER=none` (o
  `TRANSLATOR_ENABLED=0`) en `.env`. El digest sale en inglés sin tocar código.

## Modo live: Brevo + Mailsac

Para recibir el digest en un correo real **sin Gmail + app password**:

1. **Brevo** (SMTP saliente, 300 emails/día gratis):
   - Crea cuenta en [brevo.com](https://www.brevo.com).
   - Verifica tu Gmail como *sender identity*.
   - Genera una *SMTP key* en **SMTP & API**.

2. **Mailsac** (inbox entrante, 1500 calls/mes gratis):
   - Crea cuenta en [mailsac.com](https://mailsac.com).
   - Reserva una inbox: `<lo-que-sea>@mailsac.com`.
   - Genera una *API key*.

3. Edita `.env` (descomenta el bloque de modo live y rellena):

   ```env
   SMTP_HOST=smtp-relay.brevo.com
   SMTP_PORT=587
   SMTP_USER=tu-login@smtp-brevo.com
   SMTP_PASS=xxxxxxxxxxxxxxxx
   SMTP_USE_TLS=1
   FROM_ADDR=tucorreo@gmail.com
   REPLY_TO=tu-inbox@mailsac.com
   RECIPIENT=tucorreo@gmail.com

   INBOX_BACKEND=mailsac
   MAILSAC_API_KEY=k_xxxxxxxxxxxxxxxx
   MAILSAC_INBOX=tu-inbox@mailsac.com

   POLL_INTERVAL_S=2100
   ```

4. Reinicia el stack:

   ```bash
   docker compose down
   docker compose up -d --build
   ```

5. Disparar manualmente y verificar:

   ```bash
   docker compose exec digest python -c "from main import run_digest; run_digest()"
   ```

El digest llegará a tu Gmail (`From: tucorreo@gmail.com`,
`Reply-To: tu-inbox@mailsac.com`). Cuando respondas, la reply va a Mailsac; el
listener la lee por API y te manda enlaces a los PDFs.

**Rate-limit Mailsac**: el plan gratis da 1500 calls/mes; con `POLL_INTERVAL_S=2100`
(35 min) gastas ~1275 calls/mes, dejando margen para leer cuerpos y borrar mensajes.

## Deploy en VPS (Hetzner / DO / Oracle Free)

1. En tu DNS, crea un A record que apunte tu subdominio al VPS:
   `digest.tu-dominio.com -> <IP del VPS>`.
2. Abre puertos `80` y `443` en el firewall.
3. Clona el repo en el VPS y crea `.env` así:
   ```env
   SUBSCRIPTIONS_DOMAIN=digest.tu-dominio.com
   PUBLIC_BASE_URL=https://digest.tu-dominio.com
   ADMIN_EMAIL=tu@correo.com
   SUBSCRIPTIONS_SECRET=$(openssl rand -hex 32)
   # + el bloque de Resend/Brevo + Mailsac de arriba
   ```
4. `docker compose up -d --build`. Caddy obtiene el certificado de Let's
   Encrypt en la primera request.
5. Verifica: `curl -sv https://digest.tu-dominio.com/health`.

Para que Gmail no te marque como spam:

- En Resend/Brevo verifica el dominio del `FROM_ADDR` con DKIM + SPF.
- Publica un registro DMARC: `v=DMARC1; p=none` (omití `rua=mailto:...` salvo
  que uses un servicio DMARC dedicado que publique el registro de autorización
  externa requerido por RFC 7489).
- El digest ya manda `List-Unsubscribe` y `List-Unsubscribe-Post` para
  cumplir con [Gmail bulk sender requirements](https://support.google.com/a/answer/14229414).

## Apagar

```bash
docker compose down       # detiene los contenedores, conserva los volumenes
docker compose down -v    # ademas borra los volumenes (estado limpio)
```

## Notas para Windows

- **Fin de línea**: el repo incluye `.gitattributes` que fuerza LF. No cambies
  `core.autocrlf`; con clonar normal es suficiente. Esto evita que los
  Dockerfiles y el código se rompan dentro de los contenedores Linux.
- **Docker Desktop**: usa el backend WSL2. El bind mount de `./data` y `./pdfs`
  funciona sin configuración extra.
- Todos los comandos funcionan igual en PowerShell. La única diferencia es el
  intérprete de Python del helper: `python` en Windows, `python3` en macOS/Linux.

## Troubleshooting

- **El digest trae 0 papers / `429`**: `rss.arxiv.org` aplica rate-limit por
  IP y puede devolver `429` o `5xx` (el cliente espera 3 s entre categorías y
  reintenta con backoff). Espera y reintenta, o amplía tus
  categorías/keywords desde `/manage`. Para una demostración, dispara el digest **con antelación**
  para que el email ya esté en MailHog.
- **Puertos ocupados**: si algo ya usa el `1025` o el `8025`, cámbialos en
  `docker-compose.yml` (por ejemplo a `11025:1025` y `18025:8025`).
- **Nota técnica**: el cliente usa `https://rss.arxiv.org/rss/{cat}` vía
  `requests` + `ElementTree` (sin `feedparser`).

## Estructura del repo

```
arxiv-digest/
├── docker-compose.yml      # orquesta los 5 servicios en dev (incluye mailhog)
├── docker-compose.prod.yml # 4 servicios en prod (450M RAM total, sin mailhog)
├── .env.example            # plantilla de envs dev (copiar a .env)
├── .env.prod.example       # plantilla de envs prod (copiar a .env.prod)
├── .gitattributes          # normaliza fin de linea (LF)
├── caddy/
│   └── Caddyfile           # reverse proxy + HTTPS automatico
├── subscriptions/          # servicio de suscripciones (FastAPI)
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── main.py             # endpoints /, /subscribe, /confirm, /manage, /unsubscribe
│   ├── db.py               # owner de subscribers.db
│   ├── tokens.py           # firmas itsdangerous (confirm 48h, manage, unsub)
│   ├── email_outbound.py   # SMTP de confirmacion
│   ├── categories_catalog.py
│   ├── arxiv_categories.json
│   ├── templates/          # form.html, confirm_*.html, manage.html, email_confirm.*
│   └── static/             # app.css, app.js (buscador client-side)
├── digest/                 # servicio digest (per-subscriber)
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── main.py             # scheduler + healthcheck + catch-up
│   ├── daily_issue.py      # orquestación del issue diario
│   ├── arxiv_client.py     # ingesta RSS por categoría (requests + ElementTree)
│   ├── filter_engine.py    # aplica keywords/authors per-subscriber
│   ├── summary.py          # resumen extractivo para formato compacto (#4+)
│   ├── translation.py      # traducción EN->ES + caché SQLite + adapter
│   ├── archive_writer.py   # escribe ediciones públicas y preview
│   ├── email_sender.py     # compose/send del digest
│   ├── mailer.py           # seam Mailer + SmtpMailer
│   ├── subscriber_repo.py  # read subscribers, per-user state
│   ├── tokens.py           # firma URLs manage + unsubscribe
│   └── templates/digest.txt|.html
├── listener/               # servicio listener multi-subscriber
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── main.py             # poll loop + inbox guard + heartbeat
│   ├── reply_handler.py    # orquestación de replies, caps e idempotencia
│   ├── pdf_downloader.py   # descarga segura de PDFs CC/CC0 (10 MiB/PDF, 20 MiB/reply)
│   ├── subscriber_repo.py  # find_by_email, get_last_digest_snapshot
│   ├── inbox/              # backends de inbox (mailhog | mailsac)
│   │   ├── base.py         # Protocol comun
│   │   ├── mailhog.py      # cliente HTTP de MailHog
│   │   └── mailsac.py      # cliente REST de Mailsac
│   ├── reply_parser.py     # extrae numeros del reply
│   ├── email_sender.py     # responde con PDFs CC/CC0 adjuntos o enlaces
│   ├── mailer.py           # seam Mailer + SmtpMailer
│   ├── tokens.py           # firma URLs manage + unsubscribe
│   ├── db.py               # SQLite de idempotencia
│   └── templates/reply.txt|.html
├── tools/
│   ├── build_and_push.sh        # build + push de las 3 imagenes custom
│   ├── deploy.sh                # pull + up en VM de produccion
│   ├── backup_local.sh          # snapshot SQLite WAL + rotacion 7 dias
│   ├── backup_drive.sh          # upload a Google Drive via rclone (30 dias)
│   ├── send_test_reply.py       # helper para probar el flujo de reply
│   └── build_arxiv_categories.py  # refresca arxiv_categories.json
├── data/                   # estado en runtime (no versionado)
└── pdfs/                   # PDFs temporales (no versionado)
```
