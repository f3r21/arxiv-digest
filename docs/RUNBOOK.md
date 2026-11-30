# Runbook — The Daily Abstract

> Troubleshooting de los problemas más probables en prod.
> Lee de arriba a abajo cuando algo se rompa.

## Telemetria minima

| Donde | Que muestra |
|---|---|
| Healthchecks.io — Digest (`HEALTHCHECK_URL`) | Si el digest cron de las 7am corrio (`/start`, `ok`, `/fail`). Alerta si no llega ping en 25h. |
| Healthchecks.io — Listener (`HEALTHCHECK_URL_LISTENER`) | Heartbeat del listener tras cada poll limpio (period `POLL_INTERVAL_S`, grace >= 2x). |
| Healthchecks.io — Backup local (`BACKUP_HEALTHCHECK_URL`) | Si `tools/backup_local.sh` completo snapshot WAL + `PRAGMA integrity_check`. |
| Healthchecks.io — Backup Drive (`BACKUP_DRIVE_HEALTHCHECK_URL`) | Si `tools/backup_drive.sh` subio el `.tar.gz` a Google Drive. |
| UptimeRobot (`https://<tu-subdominio>/health`) | Disponibilidad HTTPS publica de Caddy + `subscriptions` cada 5 min. |
| `ssh arxiv-vm 'docker ps'` | Cuales containers estan up + healthy. |
| `ssh arxiv-vm 'docker stats --no-stream'` | RAM y CPU live por container. |
| `ssh arxiv-vm 'free -h'` | RAM total libre de la VM. |
| `ssh arxiv-vm 'tail -100 /var/log/arxiv-backup.log'` | Log del cron diario `backup_local.sh && backup_drive.sh`. |
| Logs por container | `docker compose -f docker-compose.prod.yml --env-file .env.prod logs <service> --tail 50` |

## Comandos `ssh` rapidos

Configura el alias `arxiv-vm` en `~/.ssh/config` en tu laptop (no hardcodear IPs en scripts/docs):

```sshconfig
Host arxiv-vm
    HostName <VM_IP>
    User ubuntu
    IdentityFile ~/.ssh/id_ed25519
```

```bash
SSH() { ssh arxiv-vm "$@"; }
COMPOSE() { SSH "cd ~/arxiv-digest && docker compose -f docker-compose.prod.yml --env-file .env.prod $*"; }

# Status de todos los containers
SSH 'docker ps'

# Logs ultimos 50 lines per servicio
COMPOSE 'logs digest --tail 50'
COMPOSE 'logs subscriptions --tail 50'
COMPOSE 'logs listener --tail 50'
COMPOSE 'logs caddy --tail 50'

# Restart un service
COMPOSE 'restart digest'

# Pull nueva imagen + restart
COMPOSE 'pull digest && docker compose -f docker-compose.prod.yml --env-file .env.prod up -d --force-recreate digest'

# Trigger digest manualmente
COMPOSE 'exec digest python -c "from main import run_digest; run_digest()"'

# Inspeccionar DB
COMPOSE 'exec subscriptions python -c "import sqlite3; c = sqlite3.connect(\"/app/data/subscribers.db\"); [print(r) for r in c.execute(\"SELECT id,email,confirmed_at,unsubscribed_at FROM subscribers\")]"'

# Dar de baja a mano: borrado real del suscriptor y de todo lo suyo
# (pending_confirmations, subscriber_seen_papers,
# subscriber_last_digest). Es lo mismo que hace /unsubscribe.
COMPOSE 'exec subscriptions python -c "import db; print(db.purge_subscriber(<ID>))"'
```

La baja es un borrado real, no un soft delete. No marques `unsubscribed_at`
a mano: digest y listener dejan de usar esa fila, pero subscriptions la sigue
tratando como activa (`/admin/subscribers`, `/manage`) hasta el siguiente
restart de subscriptions, que la borra junto con todos sus datos. La columna
solo queda por compatibilidad con los filtros de digest y listener.

---

## Problemas comunes y como arreglarlos

### 1. "Healthchecks alert: digest no corrio en 25h"

Causas posibles, en orden de probabilidad:

1. **arXiv multi-cat query con parens** → 0 papers → digest skip. **Ya fixeado en commit `80b4967`** pero verificar:
   ```bash
   COMPOSE 'exec digest python -c "from arxiv_client import _build_search_query; print(_build_search_query([\"cs.LG\",\"cs.AI\"]))"'
   # Debe imprimir: cat:cs.LG+OR+cat:cs.AI (SIN parens)
   ```

2. **arXiv rate-limited el IP de Oracle**. Test directo:
   ```bash
   SSH 'curl -s "https://export.arxiv.org/api/query?search_query=cat:cs.LG&max_results=5" | grep -c "<entry>"'
   # Debe imprimir: 5
   ```
   Si imprime 0: arXiv block. Mitigacion: esperar 1-2h o cambiar IP/proxy.

3. **Container digest down**. Check status, restart si hace falta:
   ```bash
   SSH 'docker ps -a | grep digest'
   COMPOSE 'restart digest'
   ```

4. **Cron disabled o `schedule` corrupto**. El daemon usa `schedule` lib en loop:
   ```bash
   COMPOSE 'logs digest --tail 20 | grep -i "scheduler\|next"'
   ```

5. **SMTP fallo todos los retries** (Resend rechazo envio, cuota de 100/dia agotada o API key invalida):
   ```bash
   COMPOSE 'logs digest --tail 50 | grep -iE "error|smtp"'
   ```

### 2. "Email no llega aunque digest haya enviado"

1. **Cuota diaria de Resend agotada (100/dia free)**: compartida entre digest, confirmaciones y replies. Si superas el tope, los envios fallan; migrar al plan pago de Resend ($20/mes) o a Postmark / SES.

2. **API key de Resend (`SMTP_PASS`) rotada/revocada**: en Resend Dashboard → API Keys → Create API Key (`Sending access`). Actualizar `.env.prod`:
   ```bash
   SSH 'cd ~/arxiv-digest && sed -i "s|^SMTP_PASS=.*|SMTP_PASS=NEW_RESEND_API_KEY|" .env.prod'
   COMPOSE 'restart digest subscriptions listener'
   ```

3. **Receiver lo marco como spam**. Check carpeta "Spam" / `Junk` del destinatario y verificar SPF/DKIM/DMARC en "Mostrar original".

### 3. "Reply para enlaces de PDFs no llega"

Flow: Reply → Mailsac inbox → listener polls cada ~35 min (`POLL_INTERVAL_S=2100`) → match sender → arma enlaces `abs`/`pdf` → SMTP reply (sin adjuntos).

1. **Reply no esta en Mailsac** (no llego del proveedor del usuario):
   ```bash
   SSH 'docker exec arxiv-listener python -c "
   import os, requests
   k = os.environ[\"MAILSAC_API_KEY\"]
   i = os.environ[\"MAILSAC_INBOX\"]
   r = requests.get(f\"https://mailsac.com/api/addresses/{i}/messages\", headers={\"Mailsac-Key\":k})
   print(len(r.json()) if r.ok else r.text)
   "'
   ```

2. **Listener no procesa** (poll de ~35 min aun no llego). Forzar:
   ```bash
   COMPOSE 'exec listener python -c "from db import init_db; init_db(); from inbox import create_backend; from main import poll_once; print(poll_once(create_backend()))"'
   ```

3. **Parser interpretacion mal**. Verificar con el reply body:
   ```bash
   COMPOSE 'exec listener python -c "from reply_parser import parse_reply; print(parse_reply(open(\"/tmp/test_body.txt\").read()))"'
   ```
   Mas info: `docs/EMAIL_AUDIT.md` y `listener/reply_parser.py`.

4. **Listener OOM kill** (mas de 150MB usados). Verificar:
   ```bash
   SSH 'docker stats --no-stream | grep listener'
   ```
   Bump el limit en `docker-compose.prod.yml`.

5. **Tope diario de respuestas alcanzado** (`REPLY_DAILY_CAP_PER_SUB=5` o `REPLY_DAILY_CAP_GLOBAL=10` por dia UTC). El listener marca el mensaje como procesado sin responder para proteger la cuota de 100/dia de Resend y loguea `WARN: sub=... hit the ... cap` (los replies envian solo enlaces, nunca adjuntos PDF).

### 4. "Caddy: 502 Bad Gateway"

Subscriptions container down. Caddy proxies bien pero el upstream falla:
```bash
COMPOSE 'logs subscriptions --tail 30'
COMPOSE 'restart subscriptions'
```

### 5. "VM se quedo sin memoria (OOM kill)"

```bash
SSH 'free -h'
SSH 'docker stats --no-stream'
```

Budget total: 956MB total, deberia haber ~330MB libres. Si esta tight:
- Reducir `ARXIV_MAX_RESULTS` (default 200, baja a 100)
- Para `POLL_INTERVAL_S` del listener: **no** lo bajes (subirlo, por ejemplo a `2400`, ahorra cuota de Mailsac — 1500 llamadas/mes en free — sin impacto en RAM)
- Restart todo: `COMPOSE 'restart'`

Hard fix: bump VM o limpiar logs viejos:
```bash
SSH 'docker system prune -af'  # cuidado, borra TODAS las imagenes no usadas
```

### 6. "Certificado HTTPS expiro"

Caddy auto-renueva via Let's Encrypt. Si fallo:
```bash
COMPOSE 'logs caddy --tail 50 | grep -iE "cert|acme"'
```

Mitigacion: restart Caddy, dispara nuevo ACME challenge.

### 7. "Suscriptor no recibe digest aunque este confirmado"

Posibles causas:
- Ya no esta en `subscribers`: la baja borra la fila; tiene que suscribirse de nuevo.
- `unsubscribed_at` no es NULL (marcado a mano) → digest no le envia, y el
  siguiente restart de subscriptions lo borra. Limpiar la columna si fue un error.
- Sus categorias no tienen papers nuevos hoy (filter devuelve []).
- Marcado como "seen" todos los papers (subscriber_seen_papers). Para retest:
  ```bash
  COMPOSE 'exec subscriptions python -c "
  import sqlite3
  c = sqlite3.connect(\"/app/data/subscribers.db\")
  c.execute(\"DELETE FROM subscriber_seen_papers WHERE subscriber_id=<ID>\").rowcount; c.commit()
  "'
  ```

### 8. "Subscribe form da 500 / 422 / etc"

```bash
COMPOSE 'logs subscriptions --tail 50 | grep -iE "error|exception"'
```

Casos comunes:
- Categoria invalida que el catalog no conoce
- Email vacio o malformado (deberia rebotar con 422)
- Rate limit hit (slowapi)

### 9. "Archive pagina muestra papers de mock"

Significa que NUNCA corrio el cron real (todos los archives son inyectados). Trigger cron real:
```bash
COMPOSE 'exec digest python -c "from main import run_digest; run_digest()"'
```

### 10. "Quiero restaurar un backup"

Backups locales: `/var/backups/arxiv/arxiv-<timestamp>.tar.gz` (ultimos 7 dias). Off-VM: `gdrive:arxiv-backup/` via `rclone` (ultimos 30 dias).

Procedimiento WAL-safe (en 7 pasos, **no** extraer sobre archivos WAL vivos):

1. Listar backups disponibles:
   ```bash
   SSH 'ls -la /var/backups/arxiv/'
   ```
2. Bajar todo el stack antes de tocar las DBs:
   ```bash
   SSH 'cd ~/arxiv-digest && docker compose -f docker-compose.prod.yml --env-file .env.prod down'
   ```
3. Respaldar `data/` actual antes de pisarlo:
   ```bash
   SSH 'cd ~/arxiv-digest && sudo cp -a data "data.pre-restore.$(date -u +%Y%m%d-%H%M)"'
   ```
4. Borrar las DBs actuales y cualquier `-wal` / `-shm` / `-journal` residual (si queda un `-wal` viejo, SQLite lo reaplica sobre la DB restaurada y la corrompe):
   ```bash
   SSH 'cd ~/arxiv-digest && sudo rm -f data/subscribers.db data/subscribers.db-wal data/subscribers.db-shm data/subscribers.db-journal data/replies_processed.db data/replies_processed.db-wal data/replies_processed.db-shm data/replies_processed.db-journal'
   ```
5. Extraer el archivo elegido en `data/`:
   ```bash
   SSH 'cd ~/arxiv-digest && sudo tar xzf /var/backups/arxiv/arxiv-YYYYMMDD-HHMM.tar.gz -C data/'
   ```
6. Verificar `PRAGMA integrity_check` en ambas DBs **ANTES** de levantar los containers:
   ```bash
   SSH 'cd ~/arxiv-digest && sudo python3 -c "
   import sqlite3
   for p in (\"data/subscribers.db\", \"data/replies_processed.db\"):
       res = sqlite3.connect(p).execute(\"PRAGMA integrity_check\").fetchone()
       print(p, res)
       assert res == (\"ok\",), res
   "'
   ```
7. Levantar el stack y verificar que todos los containers queden up/healthy:
   ```bash
   SSH 'cd ~/arxiv-digest && docker compose -f docker-compose.prod.yml --env-file .env.prod up -d && docker ps'
   ```

### 11. "Quiero hacer rollback a un deploy anterior (`IMAGE_TAG`)"

`tools/build_and_push.sh` tagea y pushea cada imagen con `:latest` y `:<git-sha>`. Para revertir en la VM sin rebuild:

```bash
SSH 'cd ~/arxiv-digest && IMAGE_TAG=<sha> ./tools/deploy.sh'
```

Para fijar esa versión entre reinicios/deploys posteriores, setear `IMAGE_TAG=<sha>` en `.env.prod` (default en `docker-compose.prod.yml`: `latest`).

> Nota CI: los workflows de GitHub Actions (`.github/workflows/ci.yml`) corren `ruff`, `pytest` y `pip-audit` en cada push/PR a `main` antes de buildear imágenes.

---

## Emergencias

### "Oracle revoco mi free tier VM"

1. Backup local NO te salva. Necesitas el backup off-VM en Google Drive (`gdrive:arxiv-backup/` via `tools/backup_drive.sh`; asegurar que el consent screen OAuth de Google Cloud este en **Production**, si no el token expira cada 7 dias).
2. Plan B: spin up VM en GCP free tier o Hetzner ($4/mes).
3. Clonar repo, restaurar `.env.prod` desde tu password manager (`chmod 600 .env.prod`) y ejecutar el restore WAL-safe (Seccion 10) con el `.tar.gz` bajado de Drive.

### "Resend SMTP suspendido o bloqueado"

1. Revisar estado del dominio, bounces y API keys en Resend Dashboard (`Domains`, `Logs`).
2. Testear credenciales SMTP de otro provider y migrar a Postmark / Amazon SES / Brevo (requiere configurar DKIM/SPF/DMARC en FreeDNS para el nuevo provider y actualizar `SMTP_*` en `.env.prod`).
3. Stop-gap: frenar el servicio `digest` (`COMPOSE 'stop digest'`) 1-2 dias hasta resolver.

### "Spam complaints altos"

1. Verificar bounce/complaint rate en Resend Dashboard.
2. Pausar envios (`COMPOSE 'stop digest'`) + revisar lista de suscriptores (¿alguien marco spam en lugar de usar `/unsubscribe`?).
3. Dar de baja al bouncer / complainer con `db.purge_subscriber(<ID>)` (ver "Comandos `ssh` rapidos").

---

## Que NO esta documentado aca (Fase 3+)

- LLM relevance scoring fallbacks
- Multi-source ingestion fallbacks
- Pro tier / billing problemas
- Migration de domain owner (FreeDNS → propia)
