# Arquitectura — The Daily Abstract

## Diagrama (Mermaid)

```mermaid
graph TB
    subgraph Internet["🌐 Internet"]
        USER[👤 Usuario]
        GMAIL[📧 Gmail SMTP<br/>500/día free]
        MAILSAC[📨 Mailsac inbox<br/>1500 polls/mes]
        ARXIV[📚 arXiv API]
        MYMEM[🌍 MyMemory<br/>50k chars/día]
        HC[❤️ healthchecks.io]
        GDRIVE[💾 Google Drive<br/>backup off-VM]
    end

    subgraph VM["🖥️ Oracle Cloud E2.1.Micro · 1 GB RAM · $0/mes"]
        CADDY[🔒 caddy<br/>TLS auto<br/>:80 :443<br/>50MB limit]
        SUB[⚙️ subscriptions<br/>FastAPI :8000<br/>150MB limit]
        DIGEST[📰 digest<br/>cron daily 7am + translation.py<br/>100MB limit]
        LIST[📥 listener<br/>poll 35min<br/>150MB limit]

        subgraph Volume["📦 ./data volume"]
            DB[(🗄️ SQLite WAL<br/>subscribers.db<br/>replies_processed.db<br/>translation_cache.db)]
            ARCH[📂 archive/<br/>{cat}/{date}.json]
        end
    end

    USER -->|HTTPS| CADDY
    CADDY -->|proxy_pass| SUB
    SUB -.->|read/write| DB
    SUB -.->|read| ARCH

    DIGEST -->|cron 07:00 ART| ARXIV
    DIGEST -->|MyMemory + SQLite cache| MYMEM
    DIGEST -->|read subs / write state| DB
    DIGEST -->|write papers| ARCH
    DIGEST -->|SMTP send| GMAIL
    GMAIL -->|📩 digest email| USER

    USER -->|✉️ reply '1 3 5'| GMAIL
    GMAIL -->|Reply-To| MAILSAC
    LIST -->|poll API| MAILSAC
    LIST -->|read snapshot| DB
    LIST -->|SMTP links| GMAIL
    GMAIL -->|PDF links| USER

    DIGEST -.->|ping ok/fail| HC
    HC -.->|alert email<br/>si 25h sin ping| USER

    Volume -->|cron 11am UTC<br/>tar.gz + rclone| GDRIVE

    style USER fill:#ede9e0,color:#1a1a1a,stroke:#b97f3d
    style VM fill:#1a1e23,color:#ede9e0,stroke:#b97f3d
    style Volume fill:#20252b,color:#d99c5e,stroke:#b97f3d
    style GMAIL fill:#f4f1ea,color:#1a1a1a
    style MAILSAC fill:#f4f1ea,color:#1a1a1a
    style ARXIV fill:#f4f1ea,color:#1a1a1a
```

## Flujo: Subscribe → Confirm → Digest → Reply → PDFs

```mermaid
sequenceDiagram
    actor U as 👤 User
    participant C as 🔒 Caddy
    participant S as ⚙️ subscriptions
    participant DB as 🗄️ SQLite
    participant G as 📧 Gmail SMTP
    participant D as 📰 digest
    participant A as 📚 arXiv
    participant M as 📨 Mailsac
    participant L as 📥 listener

    Note over U,G: 1. Subscribe flow
    U->>C: POST /subscribe (email, cats)
    C->>S: proxy
    S->>DB: INSERT pending_confirmation
    S->>G: send confirm email
    G->>U: 📩 "Welcome aboard. Click to confirm"
    U->>C: GET /confirm?token=xxx
    C->>S: proxy
    S->>DB: confirm + INSERT subscribers

    Note over D,U: 2. Daily digest (7am ART, cron)
    D->>A: fetch_papers(union of cats)
    A-->>D: 200 papers
    D->>D: filter per subscriber<br/>(unseen + keywords + max_papers)
    D->>D: translate deduplicated union<br/>(in-process SQLite cache + provider seam)
    D->>G: send digest
    D->>DB: commit last_digest snapshot + seen marks
    G->>U: 📩 "Hoy: 4 papers nuevos. Responde 1 3 5..."

    Note over U,U: 3. Reply for PDFs
    U->>G: reply "1 3"
    G->>M: Reply-To: arxiv-replies@mailsac.com
    L->>M: poll every 10min
    M-->>L: 1 new message
    L->>L: parse_reply(body) → [1, 3]
    L->>DB: get last_digest for sender
    L->>G: SMTP send with arXiv links for [1, 3]
    G->>U: 2 enlaces a PDFs
```

## Decisiones clave

| Decisión | Por qué | Alternativa rechazada |
|---|---|---|
| **4 containers prod (5 en dev)** | Lifecycles distintos (`subscriptions`, `digest`, `listener`, `caddy`; + `mailhog` en dev). Límites suman 450 MB. | Monolito o microservicio separado para `translator` (120 MB extra innecesarios) |
| **SQLite con WAL** | Cero infra. WAL = concurrent reads. 1-1000 users fit. | Postgres — overkill al inicio |
| **Caddy en lugar de nginx** | TLS automático Let's Encrypt sin config | nginx + certbot manual |
| **Resend SMTP** | 100 emails/día free con dominio verificado DKIM/SPF/DMARC | Brevo / Gmail App Password |
| **Mailsac inbox single** | Mapea sender→subscriber con DB lookup (`POLL_INTERVAL_S=2100`). No necesita SES inbound | AWS SES inbound — más complejo |
| **Traducción en `digest/translation.py`** | Free tier MyMemory 50k chars/día detrás de `TranslationProvider` seam + caché SQLite WAL que no cachea fallos | Contenedor separado o LLM pago |
| **Oracle Free Tier** | E2.1.Micro AMD, 1 GB RAM, $0/mes indefinido | GCP/AWS — costo o complejidad |
| **Mailhog para dev** | SMTP local, capture in browser. Mismo `docker-compose.yml` que prod | mocks de Python — menos fiel |

## Por qué Docker resolvió esto (vs sin Docker)

1. **Reproducibilidad** — `docker compose up` y el stack entero arranca
   igual en Mac, en CI, en Oracle. Cero "funciona en mi máquina".
2. **Memory limits declarativos** — un container malformed no se come la
   VM entera. `limits: memory: 100M` y listo.
3. **Healthchecks integrados** — Docker sabe automáticamente cuándo un
   container está roto y `restart: always` lo cicla.
4. **Volumes** — code (image, immutable) separado de data (volume, persiste).
5. **Networks** — los services se comunican por nombre DNS interno
   (`http://subscriptions:8000`) sin exponer puertos al host.
6. **Push to registry** — `docker compose pull` en VM es atomic, rollback
   trivial.
7. **Dev = prod** — el mismo YAML, diferentes `.env`. La única
   diferencia: dev usa MailHog (1 container extra), prod usa Gmail SMTP.

## Lo que NO usé y por qué

| | Por qué no |
|---|---|
| **Kubernetes** | Para 1 VM con 5 containers, docker-compose hace lo mismo con 90 líneas vs 500. K8s tiene sentido a partir de N pods replicados. |
| **Service mesh (Istio, Linkerd)** | 5 servicios no justifican mTLS automático. |
| **Message queue (Redis, RabbitMQ)** | El flujo es sync simple. La SQLite hace de queue lookup para el listener. |
| **API Gateway** | Caddy ya hace reverse proxy + TLS + headers. |
| **Logging stack (ELK, Loki)** | `docker logs` + Healthchecks.io alertas. Para 1 user es suficiente. |
| **CI/CD platform** | Build + push manual desde mi Mac. CI a futuro si hay PRs. |
| **Multi-region** | 1 VM en Santiago Chile, latencia OK para AR/Latam. |
