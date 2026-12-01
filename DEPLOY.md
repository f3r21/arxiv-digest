# Deploy a Oracle Cloud Free Tier

Guía paso a paso para poner arxiv-digest en producción **gratis**: VM AMD
E2.1.Micro (1 GB RAM) + subdominio gratis con DNS completo (FreeDNS) +
Resend con dominio verificado (DKIM/SPF/DMARC) + imágenes pre-built en
Docker Hub.

**Por qué E2.1.Micro y no A1.Flex (4 OCPU / 24 GB):** A1.Flex está saturado
en la mayoría de regiones (`Out of capacity`) y multi-region requiere
upgrade a PAYG. E2.1.Micro siempre tiene capacidad. Medido localmente el
stack idle = 155 MB de RAM, cabe holgado en 1 GB.

Tiempo estimado: **60-90 min** la primera vez, mayormente esperas (verificación
de dominio, propagación DNS).

## Pre-requisitos

Cuentas (las cuatro gratis):

1. **Oracle Cloud** — `cloud.oracle.com`. Pide tarjeta de crédito para
   verificar identidad (no te cobra si te quedás en Always Free).
2. **Docker Hub** — `hub.docker.com`. Repos públicos ilimitados gratis.
3. **FreeDNS** — `freedns.afraid.org`. Solo email.
4. **Resend** — `resend.com`. Plan gratis: 100 emails/día, 3000/mes.

Y en tu laptop:
- Un par de claves SSH (`ssh-keygen -t ed25519` si no tenés).
- Docker Desktop (para hacer el build local de las imágenes).
- `git`.

---

## 1. Crear VM en Oracle Cloud (~15 min)

1. Login → home region (Santiago / Bogotá / cualquiera disponible al firmar).
2. Hamburguesa → **Compute → Instances → Create Instance**.
3. Settings:
   - **Name**: `arxiv-digest`
   - **Image**: `Canonical Ubuntu 22.04` (default)
   - **Shape**: clic en *Change Shape* → tab **AMD** → `VM.Standard.E2.1.Micro`
     (Always Free, 1/8 OCPU, 1 GB RAM). Sin sliders (shape fija). Capacidad
     siempre disponible — sin `Out of capacity`.
   - **Networking**: dejá el VCN/subnet default. Asegurate que
     "Automatically assign public IPv4 address" esté tildado. Si el toggle
     no responde, crear VM sin IP pública y asignarla después desde
     Instance details → Attached VNICs → IPv4 Addresses → Assign Public IP.
   - **SSH keys**: pegá tu `~/.ssh/id_ed25519.pub` (o la que uses).
   - **Boot volume**: default (47 GB) es suficiente.
4. **Create**. Cuando esté `Running`, anotá la **Public IP** (la vas a usar
   todo el resto del doc — llamémosla `<IP>`).
5. Abrir puertos 80 y 443:
   - Instance details → **Subnet** → **Default Security List** → **Add Ingress Rules**.
   - Source CIDR `0.0.0.0/0`, IP Protocol `TCP`, Destination Port Range `80,443`.

---

## 2. Conectar y preparar la VM (~10 min)

```bash
ssh ubuntu@<IP>
```

Una vez dentro de la VM:

```bash
# Update OS
sudo apt-get update && sudo apt-get upgrade -y

# Instalar Docker (script oficial)
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER

# IMPORTANTE: Oracle Ubuntu trae iptables bloqueando todo por default.
# Abrir 80 y 443 dentro de la VM (la rule de Security List no es suficiente).
sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 80 -j ACCEPT
sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 443 -j ACCEPT
sudo netfilter-persistent save
# (si netfilter-persistent no existe: sudo apt-get install -y iptables-persistent)

# Salí y volvé a entrar para que el group docker tome efecto
exit
ssh ubuntu@<IP>

# Verificar
docker version
docker compose version
```

---

## 2.5. Build y push de imágenes a Docker Hub (~5 min, en TU LAPTOP)

La VM E2.1.Micro tiene CPU muy limitada (1/8 OCPU) — buildear las imágenes
Python ahí toma 10-15 min y rosa el límite de RAM. Mucho mejor build local
y push a Docker Hub, la VM solo hace pull (1-3 min).

**En tu laptop** (no en la VM):

```bash
# Una sola vez: login en Docker Hub
docker login
# Username: tu username de hub.docker.com
# Password: usá un Personal Access Token, no tu password de la cuenta:
#   hub.docker.com → Account Settings → Security → New Access Token
#   permisos: Read, Write, Delete

# Cada vez que cambies código:
cd ~/path/to/arxiv-digest
DOCKERHUB_USER=tu-username ./tools/build_and_push.sh
```

El script construye las 3 imágenes con `--platform linux/amd64` (importa si
tu laptop es Mac M1/M2/M3, la VM es AMD) y las pushea a:

- `hub.docker.com/r/tu-username/arxiv-digest-subscriptions`
- `hub.docker.com/r/tu-username/arxiv-digest-digest`
- `hub.docker.com/r/tu-username/arxiv-digest-listener`

Verificá en `hub.docker.com` que aparezcan los 3 repos públicos.

*(La traducción EN→ES corre in-process dentro de `digest` vía `TRANSLATOR_PROVIDER=mymemory` y `MYMEMORY_EMAIL` opcional).*

---

## 3. Registrar subdominio en FreeDNS (~5 min)

1. Login en `freedns.afraid.org`.
2. **Subdomains** (sidebar) → **Add a subdomain**.
3. Settings:
   - **Type**: `A`
   - **Subdomain**: lo que quieras (ej. `arxivdigest`)
   - **Domain**: cualquiera de la lista (`mooo.com`, `chickenkiller.com`, etc.
     son populares y estables).
   - **Destination**: la `<IP>` de tu VM.
   - **TTL**: 1800 (default).
4. **Save!** → quedaste con `arxivdigest.mooo.com` (por ejemplo).

Verificá la propagación:

```bash
dig +short arxivdigest.mooo.com
# debe devolver tu IP
```

Puede tardar de 1 a 10 min.

---

## 4. Verificar dominio en Resend (~10 min + esperas)

1. Login en `resend.com` → **Domains** → **Add Domain**.
2. Domain: poné tu subdominio entero (ej. `arxivdigest.mooo.com`). No el
   apex — Resend permite subdominios.
3. Resend te muestra **4 registros DNS** que tenés que crear:
   - 1 `TXT` (SPF): valor tipo `v=spf1 include:_spf.resend.com ~all`
   - 1 `TXT` o `CNAME` (DKIM): valor largo tipo `p=MII...`
   - 1 `MX` (return-path): tipo `feedback-smtp.us-east-1.amazonses.com` prio 10
   - 1 `TXT` (**DMARC, obligatorio**): crealo en FreeDNS con `Type=TXT`,
     `Subdomain=_dmarc.<tu-subdominio>`, `Value=v=DMARC1; p=none`.

   > [!WARNING]
   > **RFC 7489 — No pongas `rua=mailto:tu@gmail.com`:** los destinatarios de
   > reportes DMARC solo aceptan reportes de dominios externos si publican el
   > registro DNS `<tu-subdominio>._report._dmarc.<report-domain>`. Gmail no
   > lo publica, así que los reportes agregados fallan en silencio. Omití `rua=`
   > (`v=DMARC1; p=none`) salvo que uses un servicio DMARC dedicado que sí
   > publique ese registro.

4. **Volvé a FreeDNS** → **Subdomains** → **Add a subdomain** por CADA uno:
   - Para TXT: type=`TXT`, subdomain=lo que diga Resend (ej. `resend._domainkey`
     para DKIM, `@` para SPF, `_dmarc.<tu-subdominio>` para DMARC),
     destination=el valor.
   - Para CNAME: type=`CNAME`, subdomain= el que diga Resend, destination=el
     target.
   - Para MX: type=`MX`, subdomain=`send`, destination=el host. **Prefiero**:
     FreeDNS soporta MX en el plan gratis.
5. Volvé a Resend → **Verify Domain**. Puede tardar 5-60 min.

   ```bash
   # mientras esperás, verificá que los TXT se propagaron:
   dig +short TXT resend._domainkey.<tu-subdominio>
   dig +short TXT <tu-subdominio>
   dig +short TXT _dmarc.<tu-subdominio>
   ```

6. Cuando Resend dice **Verified**, anda a **API Keys** → **Create API Key** →
   permisos `Sending access`. Guardá la key — empieza con `re_`.
7. **Verificar headers en un email real:** después de completar la sección 8,
   abrí un digest en Gmail → menú ⋮ → **Mostrar original** ("Show Original")
   y confirmá `SPF: PASS`, `DKIM: PASS`, `DMARC: PASS` y que `DKIM-Signature`
   incluye `list-unsubscribe` y `list-unsubscribe-post` dentro de `h=` (RFC 8058).

---

## 5. (Opcional) Inbox para replies con Mailsac

Si querés que los suscriptores puedan responder con números y recibir los
papers pedidos: el listener adjunta el PDF **solo** para papers con licencia
Creative Commons / CC0 (topes: **10 MiB por PDF** y **20 MiB totales** por
respuesta) y degrada a enlaces directos (`arxiv.org/abs/<id>` y
`arxiv.org/pdf/<id>`) con atribución cuando la licencia es no exclusiva,
desconocida o excede el presupuesto de tamaño:

1. `mailsac.com` → signup → **Inboxes** → reservar uno (ej.
   `arxiv-replies@mailsac.com`). Tiene que quedar **reservado por tu cuenta**
   (privado): al arrancar, el listener llama a `GET /api/addresses/{inbox}` y,
   si el inbox es público, de otra cuenta (401) o no existe (404), loguea
   `ERROR: inbox guard refused to start` y sale con código 1 tras esperar
   `POLL_INTERVAL_S`. Un inbox público lo puede leer cualquiera.
2. **API & Webhooks** → crear API key.

### Cuota de Mailsac y `POLL_INTERVAL_S`

El plan gratis da **1500 llamadas a la API por mes**. Cada poll cuesta al
menos 1 llamada (listar el inbox), aunque no haya mensajes. Además, cada
respuesta de un suscriptor cuesta 2 más (leer el cuerpo y borrarla), un
remitente desconocido 1 (borrarlo) y cada arranque del contenedor 1 (el
chequeo de inbox privado).

```
mes de 31 días = 2.678.400 s
POLL_INTERVAL_S=600   -> 4464 polls/mes   (3x el tope: no usar)
POLL_INTERVAL_S=2100  -> 1275 polls/mes   -> quedan ~225 llamadas
                         = ~110 respuestas/mes
```

Por eso en prod se usa `POLL_INTERVAL_S=2100` (35 min): una respuesta tarda
hasta ~35 min en llegar. Si el volumen de respuestas crece, subilo (2400 s =
1116 polls/mes) en lugar de bajarlo.

Además, si un suscriptor responde a una edición vieja (`No. X` distinto al
último snapshot guardado), el listener descarta el mensaje silenciosamente con
`WARN` antes de leer el cuerpo en Mailsac y sin enviar respuesta por Resend,
por lo que no consume cuota de ninguno de los dos servicios (si el asunto no
trae `No. X`, resuelve contra el último snapshot).

### Topes diarios de respuestas

Las respuestas salen por Resend y comparten sus 100 emails/día con el digest
(1 por suscriptor) y las confirmaciones. El listener cuenta las respuestas
enviadas por día UTC en su propia DB y deja de responder al pasar
`REPLY_DAILY_CAP_PER_SUB` (default 5) o `REPLY_DAILY_CAP_GLOBAL` (default
10): marca el mensaje como procesado sin responder y loguea un `WARN` con el
id del suscriptor. Con N suscriptores, mantené
`REPLY_DAILY_CAP_GLOBAL <= 100 - N - confirmaciones esperadas`.

Si NO necesitás reply→enlaces (los suscriptores reciben el digest con links
directos a arXiv y ya), saltate Mailsac: comentá o deshabilitá el servicio
`listener` en `docker-compose.prod.yml` (con `INBOX_BACKEND=mailsac` y una
key dummy el guard de arranque falla en cerrado y el contenedor reinicia en
loop).

---

## 6. Clonar repo + configurar `.env.prod` (~5 min)

```bash
# en la VM
cd ~
git clone https://github.com/<tu-usuario>/arxiv-digest.git
cd arxiv-digest

cp .env.prod.example .env.prod
nano .env.prod
chmod 600 .env.prod
```

> [!IMPORTANT]
> **Seguridad de `.env.prod`:** dejá el archivo con `chmod 600 .env.prod` (solo lectura/escritura para `ubuntu`) y respaldá en tu password manager `SUBSCRIPTIONS_SECRET`, `SMTP_PASS`, `MAILSAC_API_KEY` y las URLs de Healthchecks.io (`HEALTHCHECK_URL`, `HEALTHCHECK_URL_LISTENER`, `BACKUP_HEALTHCHECK_URL`, `BACKUP_DRIVE_HEALTHCHECK_URL`).

Rellenar mínimo:

```env
DOCKERHUB_USER=tu-username        # el mismo que usaste en build_and_push.sh

SUBSCRIPTIONS_DOMAIN=arxivdigest.mooo.com
PUBLIC_BASE_URL=https://arxivdigest.mooo.com
ADMIN_EMAIL=tu@correo.com
SUBSCRIPTIONS_SECRET=<openssl rand -hex 32>

SMTP_HOST=smtp.resend.com
SMTP_PORT=587
SMTP_USER=resend
SMTP_PASS=re_xxxxxxxx  # la key de Resend
SMTP_USE_TLS=1
FROM_ADDR=digest@arxivdigest.mooo.com
REPLY_TO=arxiv-replies@mailsac.com
RECIPIENT=tu@correo.com  # te auto-seedea como subscriber

INBOX_BACKEND=mailsac
MAILSAC_API_KEY=k_xxxxxxxx
MAILSAC_INBOX=arxiv-replies@mailsac.com
SELF_ADDR=digest@arxivdigest.mooo.com
POLL_INTERVAL_S=2100   # 35 min; ver "Cuota de Mailsac" en la sección 5

SUBSCRIBE_RATE_PER_HOUR=5
SUBSCRIBE_RATE_PER_DAY=5

SEED_SUBSCRIBER_CATEGORIES=cs.DC,cs.AI
EXPOSE_ADMIN=0
```

Las altas nuevas de suscriptores (y `SEED_SUBSCRIBER_MAX_PAPERS` en
`.env.prod.example`) usan `max_papers = 8` por defecto, sin alterar el valor de
suscriptores ya existentes.

Generá el secret en la VM:

```bash
openssl rand -hex 32
# pegá el output como SUBSCRIPTIONS_SECRET
```

### Anti-abuso del formulario (opcional, hay defaults)

| Variable | Default | Qué hace |
|---|---|---|
| `SUBSCRIBE_RATE_PER_HOUR` | `5` | POST `/subscribe` por IP real del visitante y por hora (slowapi, en memoria). |
| `SUBSCRIBE_RATE_PER_DAY` | `5` | POST `/subscribe` por IP real del visitante y por día. Impide que una sola IP agote `CONFIRM_DAILY_CAP` con direcciones nuevas (los topes por destinatario no la frenan). Si es menor que el límite por hora, manda este. |
| `CONFIRM_DAILY_CAP` | `20` | Emails de confirmación por día UTC (reset 00:00 UTC) sumando todos los destinatarios. Resend free da 100/día compartidos con el digest: dejá margen para `suscriptores + respuestas de enlaces`. |
| `CONFIRM_TTL_HOURS` | `48` | Validez del link de confirmación. Las altas pendientes más viejas se borran al arrancar y en cada alta nueva. |
| `FORWARDED_ALLOW_IPS` | `*` (en la imagen) | IPs de proxy de las que uvicorn acepta `X-Forwarded-For`. `*` es seguro porque el puerto 8000 no se publica y Caddy reescribe el header. Si alguna vez publicás 8000, poné el CIDR de la red `internal` (`docker network inspect arxiv-digest_internal`). |

Además, sin variables: cada dirección recibe como máximo 1 confirmación cada
24 h y 3 cada 7 días. El conteo se guarda como
HMAC-SHA256(`SUBSCRIPTIONS_SECRET`, email) en `confirmation_sends` (7 días de
retención), sin el email en claro ni IPs. Cuando un tope bloquea, `/subscribe`
responde igual que si hubiera enviado y loguea
`WARN: confirmation email skipped; reason=...` (`recipient_24h`,
`recipient_7d`, `global_daily_cap` o `suppressed`) sin la dirección.

`/subscribe` responde 202 antes de enviar: el email sale en segundo plano,
así que ni el cuerpo ni la latencia delatan una dirección bloqueada. Si el
SMTP falla, el visitante igual ve "revisá tu email"; el servicio loguea
`ERROR: confirmation email send failed: ...` (sin la dirección) y libera el
cupo para que pueda reintentar.

El email de confirmación trae un link "Not you?" (`/not-me`). Al confirmarlo,
se borran las altas pendientes de esa dirección y su HMAC queda en
`confirmation_suppressions`: no recibe más confirmaciones. Para revertirlo a
pedido de la persona:

```bash
docker compose -f docker-compose.prod.yml --env-file .env.prod exec subscriptions \
  python -c "import sqlite3, tokens; c = sqlite3.connect('/app/data/subscribers.db'); c.execute('DELETE FROM confirmation_suppressions WHERE recipient_hmac = ?', (tokens.email_hmac('persona@ejemplo.com'),)); c.commit()"
```

Cambiar `SUBSCRIPTIONS_SECRET` invalida los links y también vacía en la
práctica los topes por destinatario y las supresiones (el HMAC cambia).

---

## 7. Deploy! (~3 min)

```bash
./tools/deploy.sh
```

El script valida que `.env.prod` no tenga placeholders, hace
`docker compose pull` (descarga las **3 imágenes custom** `subscriptions`,
`digest` y `listener` más `caddy:2-alpine` desde Docker Hub; 4 contenedores en
prod con límites totales de `450M` RAM en `docker-compose.prod.yml`), luego
`up -d`, espera healthchecks y muestra status + URLs. **Sin build en la VM**
— por eso es rápido (~1-3 min vs 10-15 min de build directo).

Si todo va bien:

```bash
curl https://arxivdigest.mooo.com/health
# {"status":"ok"}

# Verificar que el stack cabe en RAM
docker stats --no-stream
# La suma de MEM USAGE debe ser <500 MB
free -h
# available debe ser >300 MB
```

La primera request a HTTPS hace que Caddy emita el certificado de Let's
Encrypt (puede tardar 30 s).

**Para actualizar código después:**
```bash
# en tu laptop
./tools/build_and_push.sh        # rebuilds + pushes (:latest y :<git-sha>)
# en la VM
./tools/deploy.sh                # pull + up (Docker detecta cambios y reinicia)
```

**Rollback a una versión anterior (`IMAGE_TAG`):**

`tools/build_and_push.sh` publica cada imagen con `:latest` y `:<git-sha>` (commit corto). Para volver a un build anterior en la VM:
```bash
IMAGE_TAG=<sha> ./tools/deploy.sh
```
Si necesitás que el pin sobreviva futuros `./tools/deploy.sh` sin env var, definí `IMAGE_TAG=<sha>` en `.env.prod` (por defecto `docker-compose.prod.yml` usa `${IMAGE_TAG:-latest}`).

---

## 8. Verificar end-to-end

1. **Form**: abrir `https://arxivdigest.mooo.com/` en el navegador. Suscribir
   tu propio email.
2. **Confirmación**: revisar inbox (Gmail). Si el email no llega:
   - Revisar spam.
   - `docker compose -f docker-compose.prod.yml --env-file .env.prod logs subscriptions`
     — buscar "RESULT: email enviado".
   - Si Resend dice rechazado, revisar verificación de dominio.
3. **Confirmar**: click en el link → ver "Listo".
4. **Disparar digest**:

   ```bash
   docker compose -f docker-compose.prod.yml --env-file .env.prod exec digest \
     python -c "from main import run_digest; run_digest()"
   ```

   Si arXiv te bloquea (`fetched 0 papers`), esperá unas horas o probá con
   menos categorías. Para la demo, dispará con horas de antelación.

5. **Reply→PDFs/enlaces**: responder el digest desde el Gmail con "1 3 5". El
   listener (poll cada 35 min en prod) levanta el reply de Mailsac, adjunta el
   PDF para los papers con licencia Creative Commons / CC0 (topes: 10 MiB por
   PDF, 20 MiB totales por respuesta) y degrada a enlaces directos
   (`arxiv.org/abs/<id>` y `arxiv.org/pdf/<id>`) con atribución para licencias
   no exclusivas, desconocidas o fuera de presupuesto.

---

## 8.5. Backups y Monitoring

### Backups diarios (local + Google Drive)

Configurá en la VM el cron de `ubuntu` (`crontab -e`) encadenando ambos scripts con `&&`:

```cron
0 8 * * * /home/ubuntu/arxiv-digest/tools/backup_local.sh && /home/ubuntu/arxiv-digest/tools/backup_drive.sh >> /var/log/arxiv-backup.log 2>&1
```

- **Por qué `&&` y no `;`:** si `backup_local.sh` falla, `backup_drive.sh` **aborta** en lugar de subir un snapshot viejo o incompleto a Drive.
- **`tools/backup_local.sh`:** toma un snapshot online consistente en modo WAL mediante `sqlite3.backup` (`subscribers.db` y `replies_processed.db`), verifica `PRAGMA integrity_check`, aplica permisos `0600` sobre los artefactos y usa `sudo` automáticamente si los `-wal`/`-shm` creados por los contenedores pertenecen a `root`. Mantiene los últimos 7 backups locales en `/var/backups/arxiv/`.
- **`tools/backup_drive.sh`:** sube el último `.tar.gz` a `gdrive:arxiv-backup/` vía `rclone` y rota archivos con más de 30 días.

> [!WARNING]
> **Google Cloud OAuth para `rclone`:** si dejás la app OAuth en modo **"Testing"**, Google expira el refresh token de Drive cada **7 días** y los backups se rompen en silencio. En Google Cloud Console → *OAuth consent screen*, pasá la app a **Production** (podés mantenerla privada/interna para tu propia cuenta sin enviar a verificación pública).

### Monitoring (Healthchecks.io + UptimeRobot)

Creá **4 checks** gratuitos en [healthchecks.io](https://healthchecks.io) y cargá sus URLs en `.env.prod`:

| Variable | Qué monitorea | Cuándo pingea |
|---|---|---|
| `HEALTHCHECK_URL` | Digest diario (`digest/main.py`) | `/start`, `ok` o `/fail` en cada corrida (`0 7 * * *`, grace `25h`; incluye `quota_exceeded=1` ante errores SMTP de cuota/rate-limit) |
| `HEALTHCHECK_URL_LISTENER` | Listener de replies (`listener/main.py`) | Al terminar cada poll sin errores (`period = POLL_INTERVAL_S`, grace `>= 2 × POLL_INTERVAL_S`) |
| `BACKUP_HEALTHCHECK_URL` | Backup local (`tools/backup_local.sh`) | Tras completar snapshot + `PRAGMA integrity_check` (diario, grace `25h`) |
| `BACKUP_DRIVE_HEALTHCHECK_URL` | Backup off-VM (`tools/backup_drive.sh`) | Tras subir el `.tar.gz` a Google Drive (diario, grace `25h`) |

Además, configurá un monitor HTTP(S) gratuito en [UptimeRobot](https://uptimerobot.com) apuntando a `https://<tu-subdominio>/health` (cada 5 min) para recibir alerta inmediata si Caddy o `subscriptions` dejan de responder.

---

## 9. Preparar la demo de clase

```bash
# en tu laptop
brew install qrencode    # macOS
qrencode -o digest-qr.png "https://arxivdigest.mooo.com/"
```

Slide simple:
- Título: "arxiv-digest - suscribite"
- QR centrado, grande
- URL como texto debajo (por si el QR no scaneo)
- "Elegí tus categorías arXiv. Recibís un digest diario, podés responder con números y te llegan los PDFs (CC/CC0 adjuntos o enlace directo)."

Plan B: si arXiv blockea durante la demo, dispará un `run_digest` con papers
mockeados igual que hiciste en testing (override de `fetch_papers`).

---

## Troubleshooting

**Caddy no emite cert.**
```bash
docker compose -f docker-compose.prod.yml logs caddy | grep -i acme
```
Causas comunes: DNS no propagado (`dig` tu dominio), puertos 80/443 cerrados
en Oracle Security List o iptables, dominio con typo en `.env.prod`.

**Resend rechaza emails / Alerta de cuota SMTP.**
- Verificar que el dominio está `Verified` en Resend dashboard.
- Verificar que `FROM_ADDR=digest@TU-DOMINIO` (no el sandbox `onboarding@resend.dev`).
- Plan free: **100 emails/día** (~70–90 suscriptores diarios dejando margen para
  confirmaciones y replies). Si `digest` recibe un error SMTP `429` o
  `450`/`451`/`452`/`550` de cuota/rate-limit, aborta el envío restante y envía
  un ping `/fail` a `HEALTHCHECK_URL` con cuerpo `quota_exceeded=1` para
  disparar la alerta en Healthchecks.io.

**No llega el email de confirmación.**
```bash
docker compose -f docker-compose.prod.yml logs subscriptions | grep -E "confirmation email (skipped|send failed)"
```
`send failed` es un error de SMTP (ver "Resend rechaza emails").
`reason=global_daily_cap` significa que se agotó `CONFIRM_DAILY_CAP` del día
UTC; si aparece temprano en el día UTC, sospechá de una fuente que manda
altas en ráfaga y bajá `SUBSCRIBE_RATE_PER_DAY`. `recipient_24h`/`recipient_7d`
significa que esa dirección ya recibió su cupo; `suppressed`, que alguien
usó el link "Not you?" (ver arriba cómo revertirlo).

**Mailsac no recibe replies.**
- Verificar que `REPLY_TO=tu-inbox@mailsac.com` matchea el inbox creado.
- Confirmar API key activa.
- Si el listener se reinicia en loop con `ERROR: inbox guard refused to
  start`, el inbox no está reservado por la cuenta de la API key.

**Out of memory** (posible en E2.1.Micro de 1 GB; el stack idle usa ~155 MB).
```bash
docker stats
free -h
# Si algún container murió con exit 137 (OOM kill):
docker compose -f docker-compose.prod.yml --env-file .env.prod logs <svc> | tail
# Subir el limit en docker-compose.prod.yml para ese servicio (+50 MB)
# y rebuild/repush en local, luego ./tools/deploy.sh
```

Como fallback, podés crear un swap file de 1 GB en la VM:
```bash
sudo fallocate -l 1G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
free -h
```

**Update del código** (después de cambiar algo en tu laptop).
```bash
# en tu laptop
./tools/build_and_push.sh        # rebuild + push de las 3 imágenes custom (subscriptions, digest, listener)
# en la VM (SSH)
cd ~/arxiv-digest
./tools/deploy.sh --git-pull     # git pull (para refrescar compose/Caddyfile) + pull imágenes + up
```

**Build de imágenes en Mac M1/M2/M3.**
El script `build_and_push.sh` ya pasa `--platform linux/amd64`. Para verificar
que la imagen subida es AMD64 (la VM la rechazaría si subiste ARM):
```bash
docker manifest inspect tu-username/arxiv-digest-subscriptions:latest | grep architecture
# debe decir "amd64"
```

**Logs útiles.**
```bash
docker compose -f docker-compose.prod.yml --env-file .env.prod logs -f digest
docker compose -f docker-compose.prod.yml --env-file .env.prod logs -f subscriptions
docker compose -f docker-compose.prod.yml --env-file .env.prod logs -f caddy
```

---

## Costos esperados

| Componente | Plan | Costo |
|---|---|---|
| Oracle Cloud VM (AMD E2.1.Micro) | Always Free | $0 |
| Docker Hub | Free (repos públicos ilimitados) | $0 |
| FreeDNS subdomain | Free tier | $0 |
| Resend SMTP | Free (100 emails/día) | $0 |
| Mailsac inbox | Free (1500 calls/mes) | $0 |
| **Total** | | **$0/mes** |

Si superás los 100 emails/día de Resend (~70–90 suscriptores que reciben todos
los días, descontando el margen de confirmaciones y replies), Resend cobra
**$20/mes por 50k emails**. Mucho margen.
