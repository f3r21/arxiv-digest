"""The Daily Abstract - servicio de suscripciones (FastAPI).

Double opt-in: POST /subscribe -> email con token -> GET /confirm activa.
Edit profile: GET/POST /manage?token=...
"""

import hashlib
import json
import logging
import os
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Annotated
from urllib.parse import quote

import archive_repo
import categories_catalog as cats
import db
import dns.exception
import dns.resolver
import email_outbound
import tokens
from disposable_email_domains import blocklist as _DISPOSABLE_PKG_BLOCKLIST
from email_validator import EmailNotValidError, caching_resolver, validate_email
from fastapi import BackgroundTasks, FastAPI, Form, HTTPException, Query, Request
from fastapi.responses import (
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address

# Each message carries its own tag (INIT:, RESULT:, WARN:, ...).
LOG_FORMAT = "%(asctime)s %(name)s %(message)s"

logger = logging.getLogger("subscriptions")
logging.basicConfig(level=logging.INFO, format=LOG_FORMAT)

PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/")
SUBSCRIBE_RATE_PER_HOUR = int(os.environ.get("SUBSCRIBE_RATE_PER_HOUR", "5"))
# Per-IP daily limit, so a single source cannot drain CONFIRM_DAILY_CAP with
# a stream of fresh addresses that the per-recipient caps never see.
SUBSCRIBE_RATE_PER_DAY = int(os.environ.get("SUBSCRIBE_RATE_PER_DAY", "5"))
# Confirmation emails per UTC day across all recipients. Resend's free tier
# allows 100 emails/day shared with the digest, so keep this well below it.
CONFIRM_DAILY_CAP = int(os.environ.get("CONFIRM_DAILY_CAP", "20"))

DISPOSABLE_BLOCKLIST = {
    d.strip().lower()
    for d in os.environ.get("DISPOSABLE_DOMAIN_BLOCKLIST", "").split(",")
    if d.strip()
}
MAX_KEYWORDS = 30

TEMPLATES_DIR = Path(__file__).parent / "templates"
STATIC_DIR = Path(__file__).parent / "static"


def _compute_static_version(static_dir: Path) -> str:
    h = hashlib.sha256()
    for name in ("app.css", "app.js"):
        p = static_dir / name
        if p.exists():
            h.update(p.read_bytes())
    return h.hexdigest()[:12]


STATIC_VERSION = _compute_static_version(STATIC_DIR)
DATA_DIR = Path("/app/data")
PUBLIC_PREVIEW_PATH = DATA_DIR / "public_digest_preview.json"
PREVIEW_CACHE_TTL_S = 300  # 5 min

templates = Jinja2Templates(directory=str(TEMPLATES_DIR))

limiter = Limiter(key_func=get_remote_address)


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Startup: init DB, catalog, seed; shutdown: nada que cerrar."""
    db.init_db()
    purged = db.purge_legacy_unsubscribed()
    if purged:
        logger.info("INIT: purged %d legacy soft-deleted subscribers", purged)
    orphans = db.purge_orphan_digest_rows()
    if orphans:
        logger.info("INIT: purged %d orphan digest rows", orphans)
    pruned = db.prune_expired_pending(tokens.CONFIRM_TTL_HOURS)
    logger.info("INIT: pruned %d expired pending confirmations", pruned)
    cats.load()
    seed_from_env()
    logger.info("INIT: subscriptions arrancado; base_url=%s", PUBLIC_BASE_URL)
    yield


app = FastAPI(title="The Daily Abstract", lifespan=lifespan)
app.state.limiter = limiter
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def _wants_html(request: Request) -> bool:
    """True when the client prefers HTML over JSON (browsers vs API/test clients)."""
    accept = request.headers.get("accept", "").lower()
    html_pos = accept.find("text/html")
    if html_pos == -1:
        return False
    json_pos = accept.find("application/json")
    return json_pos == -1 or html_pos < json_pos


@app.exception_handler(RateLimitExceeded)
async def _rate_limit_handler(request: Request, exc: RateLimitExceeded) -> Response:
    if _wants_html(request):
        return templates.TemplateResponse(
            request,
            "form.html",
            _common_ctx(
                request,
                grouped_categories=cats.grouped(),
                email_value="",
                selected_codes=set(),
                keywords_str="",
                max_papers=4,
                form_error=(
                    "Too many attempts from this address. Wait a bit and try again "
                    "— confirmation links already sent remain valid for 48 hours."
                ),
                form_token=tokens.make_form_token(),
            ),
            status_code=429,
        )
    return JSONResponse(
        status_code=429,
        content={"error": "rate_limit_exceeded", "detail": str(exc.detail)},
    )


# === Quick presets para la landing ===
# IDs coinciden con `data-preset-id` en las templates (Claude Design handoff).
# Es solo UI/cliente: el server valida individualmente cada codigo.
PRESETS = [
    {"id": "ml", "label": "Machine Learning", "codes": ["cs.LG", "cs.AI", "stat.ML", "cs.NE"]},
    {
        "id": "distsys",
        "label": "Distributed Systems",
        "codes": ["cs.DC", "cs.OS", "cs.NI", "cs.SY"],
    },
    {"id": "theory", "label": "Theory", "codes": ["cs.CC", "cs.DS", "cs.IT", "cs.GT", "math.CO"]},
    {"id": "nlp", "label": "NLP", "codes": ["cs.CL", "cs.IR"]},
    {"id": "cv", "label": "Computer Vision", "codes": ["cs.CV"]},
    {"id": "sec", "label": "Security", "codes": ["cs.CR"]},
    {"id": "robotics", "label": "Robotics", "codes": ["cs.RO", "cs.SY"]},
]


def seed_from_env() -> None:
    """Crea automaticamente el suscriptor seed desde RECIPIENT (compat)."""
    email = os.environ.get("RECIPIENT", "").strip().lower()
    if not email or email.endswith("@local"):
        return
    if db.find_by_email(email):
        return
    seed_cats_raw = os.environ.get("SEED_SUBSCRIBER_CATEGORIES", "cs.DC").split(",")
    seed_cats = cats.validate_codes([c for c in seed_cats_raw if c.strip()])
    seed_kws = [
        k.strip()
        for k in os.environ.get("SEED_SUBSCRIBER_KEYWORDS", "").split(",")
        if k.strip()
    ]
    if not seed_cats:
        logger.warning("WARN: SEED_SUBSCRIBER_CATEGORIES vacio o invalido; no seed")
        return
    seed_max_papers = int(os.environ.get("SEED_SUBSCRIBER_MAX_PAPERS", "4"))
    sub_id = db.insert_subscriber(
        email=email,
        categories=seed_cats,
        keywords=seed_kws[:MAX_KEYWORDS],
        max_papers=seed_max_papers,
        source="seed",
    )
    logger.info(
        "INIT: seed subscriber id=%d categories=%s",
        sub_id, seed_cats,
    )


def _today_label() -> str:
    return date.today().strftime("%d %b %Y")


def _common_ctx(request: Request, **extra) -> dict:
    """Context compartido para todos los templates (masthead, footer, etc.).

    `canonical_url` se construye respetando PUBLIC_BASE_URL (no `request.url`,
    que detras de un reverse proxy resuelve al hostname interno y rompe los
    previews de OG/Twitter cards).
    """
    canonical_url = f"{PUBLIC_BASE_URL}{request.url.path}"
    return {
        "request": request,
        "today_label": _today_label(),
        "canonical_url": canonical_url,
        "public_base_url": PUBLIC_BASE_URL,
        "static_version": STATIC_VERSION,
        **extra,
    }


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/robots.txt", response_class=PlainTextResponse)
def robots_txt() -> str:
    return (
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /confirm\n"
        "Disallow: /subscribe/sent\n"
        "Disallow: /manage\n"
        "Disallow: /unsubscribe\n"
        "Disallow: /not-me\n"
        "Disallow: /admin/\n"
        "Disallow: /health\n"
        "Disallow: /categories.json\n"
        "Disallow: /presets.json\n"
        "\n"
        f"Sitemap: {PUBLIC_BASE_URL}/sitemap.xml\n"
    )


@app.get("/sitemap.xml")
def sitemap_xml() -> Response:
    base = PUBLIC_BASE_URL
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
        f"  <url><loc>{base}/</loc><changefreq>daily</changefreq><priority>1.0</priority></url>",
        (
            f"  <url><loc>{base}/privacy</loc>"
            "<changefreq>monthly</changefreq><priority>0.3</priority></url>"
        ),
        (
            f"  <url><loc>{base}/terms</loc>"
            "<changefreq>monthly</changefreq><priority>0.3</priority></url>"
        ),
        (
            f"  <url><loc>{base}/archive</loc>"
            "<changefreq>daily</changefreq><priority>0.8</priority></url>"
        ),
    ]
    for category, _n in archive_repo.list_categories():
        lines.append(
            f"  <url><loc>{base}/archive/{category}</loc>"
            "<changefreq>daily</changefreq><priority>0.7</priority></url>"
        )
        for date_str in archive_repo.list_editions(category):
            lines.append(
                f"  <url><loc>{base}/archive/{category}/{date_str}</loc>"
                "<changefreq>monthly</changefreq><priority>0.5</priority></url>"
            )
    lines.append("</urlset>")
    return Response(content="\n".join(lines) + "\n", media_type="application/xml")


@app.get("/categories.json")
def categories_json() -> list[dict[str, str]]:
    return cats.load()


@app.get("/presets.json")
def presets_json() -> list[dict]:
    return PRESETS


@app.get("/", response_class=HTMLResponse)
def form_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "form.html",
        _common_ctx(
            request,
            grouped_categories=cats.grouped(),
            email_value="",
            selected_codes=set(),  # ninguna pre-seleccionada en la landing
            keywords_str="",
            max_papers=4,
            form_error=None,
            form_token=tokens.make_form_token(),
        ),
    )


@app.get("/subscribe/sent", response_class=HTMLResponse)
def subscribe_sent_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request, "subscribe_sent.html", _common_ctx(request))


# === Preview pipeline ===

_preview_cache: dict | None = None
_preview_cache_at: float = 0.0
_PREVIEW_MOCK: dict = {
    "issue": None,
    "sent_at": None,
    "is_mock": True,
    "papers": [
        {
            "arxiv_id": "2510.12345",
            "title": "Linear-Time Attention via Structured State Spaces",
            "authors": ["A. Researcher", "B. Coauthor"],
            "abstract": (
                "We present a transformer architecture that scales linearly with sequence length, "
                "evaluated on language modeling benchmarks with competitive perplexity."
            ),
            "match_reason": "transformer",
        },
        {
            "arxiv_id": "2510.67890",
            "title": "Federated Scheduling for Edge Kubernetes Clusters",
            "authors": ["C. Author"],
            "abstract": (
                "A control-plane design that coordinates pod placement across geographically "
                "distributed edge nodes with sub-100ms latency targets."
            ),
            "match_reason": "kubernetes",
        },
        {
            "arxiv_id": "2510.13579",
            "title": "Sparse-Reward Reinforcement Learning Without Shaping",
            "authors": ["D. Researcher"],
            "abstract": (
                "We propose an intrinsic motivation signal that allows agents to learn from "
                "sparse rewards without engineered reward shaping, with SOTA results on Atari."
            ),
            "match_reason": "reinforcement learning",
        },
    ],
}


def _load_preview() -> dict:
    """Lee public_digest_preview.json con cache; fallback a mockup."""
    global _preview_cache, _preview_cache_at
    now = time.time()
    if _preview_cache is not None and (now - _preview_cache_at) < PREVIEW_CACHE_TTL_S:
        return _preview_cache
    data: dict
    try:
        raw = PUBLIC_PREVIEW_PATH.read_text(encoding="utf-8")
        data = json.loads(raw)
        if not data.get("papers"):
            data = _PREVIEW_MOCK
    except (FileNotFoundError, json.JSONDecodeError):
        data = _PREVIEW_MOCK
    # truncar a top 3 para la landing
    data = dict(data)
    data["papers"] = list(data.get("papers") or [])[:3]
    _preview_cache = data
    _preview_cache_at = now
    return data


@app.get("/preview", response_class=HTMLResponse)
def preview_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "_digest_preview.html",
        _common_ctx(request, preview=_load_preview(), standalone=True),
    )


# === Subscribe (existente, sin cambios funcionales) ===


def _parse_keywords(raw: str) -> list[str]:
    if not raw:
        return []
    return [k.strip() for k in raw.split(",") if k.strip()][:MAX_KEYWORDS]


_dns_resolver = None


def _get_dns_resolver():
    global _dns_resolver
    if _dns_resolver is None:
        _dns_resolver = caching_resolver(timeout=5)
    return _dns_resolver


def _validate_email_address(raw_email: str) -> tuple[str | None, tuple[str, str, str] | None]:
    """Validate and normalize email.

    Returns (email_norm, None) or (None, (code, detail, html_msg)).
    """
    check_deliverability = os.environ.get("EMAIL_CHECK_DELIVERABILITY", "1") == "1"
    test_env = os.environ.get("EMAIL_TEST_ENV", "0") == "1"
    try:
        kwargs: dict = {
            "check_deliverability": check_deliverability,
            "test_environment": test_env,
        }
        if check_deliverability:
            kwargs["dns_resolver"] = _get_dns_resolver()
        info = validate_email(raw_email, **kwargs)
    except (dns.exception.Timeout, dns.resolver.NoNameservers) as exc:
        logger.warning(
            "WARN: transient DNS error during email validation (%s); allowing signup",
            type(exc).__name__,
        )
        try:
            info = validate_email(
                raw_email, check_deliverability=False, test_environment=test_env
            )
        except EmailNotValidError as syntax_exc:
            return None, (
                "invalid_email",
                f"email invalido: {syntax_exc}",
                "That doesn't look like a valid email address. Check for typos and try again.",
            )
    except EmailNotValidError as exc:
        return None, (
            "invalid_email",
            f"email invalido: {exc}",
            "That doesn't look like a valid email address. Check for typos and try again.",
        )

    normalized = info.normalized.lower()
    domain = normalized.rsplit("@", 1)[-1]
    if check_deliverability and getattr(info, "mx", None) is None:
        logger.warning(
            "WARN: email MX check inconclusive for domain=%s; allowing signup",
            domain,
        )
    if domain in DISPOSABLE_BLOCKLIST or domain in _DISPOSABLE_PKG_BLOCKLIST:
        return None, (
            "disposable_domain",
            "dominio no permitido",
            "Disposable email domains aren't supported. Please use a permanent email address.",
        )
    return normalized, None


def _subscribe_error_response(
    request: Request,
    *,
    error_code: str,
    detail: str,
    form_error: str,
    email: str,
    valid_cats: list[str],
    keywords: str,
    max_papers: int,
) -> Response:
    if _wants_html(request):
        return templates.TemplateResponse(
            request,
            "form.html",
            _common_ctx(
                request,
                grouped_categories=cats.grouped(),
                email_value=email,
                selected_codes=set(valid_cats),
                keywords_str=keywords,
                max_papers=max_papers,
                form_error=form_error,
                form_token=tokens.make_form_token(),
            ),
            status_code=400,
        )
    return JSONResponse(
        status_code=400,
        content={"error": error_code, "detail": detail},
    )


def _send_confirmation_email(
    email_norm: str, payload: dict, categories: list[str], send_id: int
) -> None:
    """Background half of /subscribe: store the pending row and send the email.

    Runs after the response has gone out, so SMTP latency or failure never
    shows in the response. On failure the pending row is deleted and the
    budget slot is given back so the visitor can retry.
    """
    token_hash: str | None = None
    try:
        token = tokens.make_confirm_token(email_norm)
        h = tokens.hash_token(token)
        db.store_pending(h, email_norm, payload)
        token_hash = h
        email_outbound.send_confirmation(email_norm, token, categories)
    except Exception as exc:
        if token_hash is not None:
            try:
                db.delete_pending_by_hash(token_hash)
            except Exception as cleanup_exc:
                logger.warning("WARN: pending confirmation cleanup failed: %s", cleanup_exc)
        try:
            db.release_confirmation_send(send_id)
        except Exception as release_exc:
            logger.warning("WARN: confirmation send release failed: %s", release_exc)
        reason = str(exc).replace(email_norm, "<redacted>")
        logger.error("ERROR: confirmation email send failed: %s", reason)


def _subscribe_rate_limits() -> str:
    """Per-IP limits for POST /subscribe, read on each request."""
    return f"{SUBSCRIBE_RATE_PER_HOUR}/hour;{SUBSCRIBE_RATE_PER_DAY}/day"


def _subscribe_fake_success(request: Request, email: str) -> Response:
    """Return normal-looking success response without sending email or writing DB."""
    if _wants_html(request):
        return RedirectResponse("/subscribe/sent", status_code=303)
    return JSONResponse(
        {"status": "pending_confirmation", "email": email.strip().lower()},
        status_code=202,
    )


@app.post("/subscribe")
@limiter.limit(_subscribe_rate_limits)
def subscribe(
    request: Request,
    background_tasks: BackgroundTasks,
    email: Annotated[str, Form()],
    categories: Annotated[list[str], Form()] = [],  # noqa: B006  # FastAPI Form() default
    keywords: Annotated[str, Form()] = "",
    max_papers: Annotated[int, Form()] = 15,
    website: Annotated[str, Form()] = "",
    form_token: Annotated[str, Form()] = "",
) -> Response:
    valid_cats = cats.validate_codes(categories)
    if website.strip():
        logger.warning("WARN: subscribe honeypot triggered")
        return _subscribe_fake_success(request, email)

    if os.environ.get("REQUIRE_FORM_TOKEN", "1") == "1":
        max_age = int(os.environ.get("BOT_MAX_FORM_AGE_SECONDS", "7200"))
        min_submit = float(os.environ.get("BOT_MIN_SUBMIT_SECONDS", "2"))
        status, age = tokens.read_form_token_age(form_token, max_age=max_age)
        if status == "invalid":
            logger.warning("WARN: subscribe invalid form_token")
            return _subscribe_fake_success(request, email)
        if status == "expired":
            return _subscribe_error_response(
                request,
                error_code="form_expired",
                detail="form expired",
                form_error="This form expired — please submit again.",
                email=email,
                valid_cats=valid_cats,
                keywords=keywords,
                max_papers=max_papers,
            )
        if age is not None and age < min_submit:
            return _subscribe_error_response(
                request,
                error_code="submitted_too_fast",
                detail="submitted too fast",
                form_error="Please wait a moment and submit again.",
                email=email,
                valid_cats=valid_cats,
                keywords=keywords,
                max_papers=max_papers,
            )

    email_norm, email_err = _validate_email_address(email)
    if email_err is not None:
        error_code, detail, form_error = email_err
        return _subscribe_error_response(
            request,
            error_code=error_code,
            detail=detail,
            form_error=form_error,
            email=email,
            valid_cats=valid_cats,
            keywords=keywords,
            max_papers=max_papers,
        )

    if not valid_cats:
        return _subscribe_error_response(
            request,
            error_code="no_categories",
            detail="elige al menos una categoria valida",
            form_error="Pick at least one arXiv category so we know what to send you.",
            email=email,
            valid_cats=valid_cats,
            keywords=keywords,
            max_papers=max_papers,
        )
    if len(valid_cats) > 20:
        return _subscribe_error_response(
            request,
            error_code="too_many_categories",
            detail="maximo 20 categorias",
            form_error=f"Choose up to 20 categories (you have {len(valid_cats)} selected).",
            email=email,
            valid_cats=valid_cats,
            keywords=keywords,
            max_papers=max_papers,
        )
    kws = _parse_keywords(keywords)
    max_p = max(1, min(int(max_papers), 30))

    payload = {
        "categories": valid_cats,
        "keywords": kws,
        "max_papers": max_p,
    }
    # Blocked and allowed requests do the same work before responding (prune,
    # reserve) and return the same body; the send itself happens after the
    # response. Neither the body nor the latency reveals a capped or
    # suppressed address.
    db.prune_expired_pending(tokens.CONFIRM_TTL_HOURS)
    decision = db.reserve_confirmation_send(
        tokens.email_hmac(email_norm), daily_cap=CONFIRM_DAILY_CAP
    )
    if decision.allowed:
        background_tasks.add_task(
            _send_confirmation_email, email_norm, payload, valid_cats, decision.send_id
        )
    else:
        # The log omits the address on purpose.
        logger.warning("WARN: confirmation email skipped; reason=%s", decision.reason)

    if _wants_html(request):
        return RedirectResponse("/subscribe/sent", status_code=303)

    return JSONResponse(
        {"status": "pending_confirmation", "email": email_norm},
        status_code=202,
    )


@app.get("/confirm", response_class=HTMLResponse)
def confirm(request: Request, token: Annotated[str, Query()]) -> HTMLResponse:
    email = tokens.read_confirm_token(token)
    if not email:
        return templates.TemplateResponse(
            request,
            "confirm_expired.html",
            _common_ctx(request),
            status_code=400,
        )
    pending = db.pop_pending(tokens.hash_token(token))
    if pending is None:
        return templates.TemplateResponse(
            request,
            "confirm_expired.html",
            _common_ctx(request),
            status_code=400,
        )
    payload = pending["payload"]
    sub_id = db.insert_subscriber(
        email=email,
        categories=list(payload.get("categories") or []),
        keywords=list(payload.get("keywords") or []),
        max_papers=int(payload.get("max_papers") or 15),
        source="web",
    )
    logger.info("RESULT: confirm OK id=%d", sub_id)
    manage_url = f"{PUBLIC_BASE_URL}/manage?token={tokens.make_manage_token(sub_id)}"
    subscriber = db.get_subscriber_by_id(sub_id)
    return templates.TemplateResponse(
        request,
        "confirm_ok.html",
        _common_ctx(
            request,
            email=email,
            categories=payload.get("categories") or [],
            subscriber=subscriber,
            manage_url=manage_url,
        ),
    )


# === "This wasn't me" (link in the confirmation email) ===


@app.get("/not-me", response_class=HTMLResponse)
def not_me_get(request: Request, token: Annotated[str, Query()]) -> HTMLResponse:
    """Ask before acting: mail scanners prefetch GET links."""
    if tokens.read_not_me_token(token) is None:
        return templates.TemplateResponse(
            request, "not_me.html", _common_ctx(request, state="invalid"), status_code=400
        )
    return templates.TemplateResponse(
        request, "not_me.html", _common_ctx(request, state="ask", token=token)
    )


@app.post("/not-me", response_class=HTMLResponse)
def not_me_post(request: Request, token: Annotated[str, Form()]) -> HTMLResponse:
    email = tokens.read_not_me_token(token)
    if email is None:
        return templates.TemplateResponse(
            request, "not_me.html", _common_ctx(request, state="invalid"), status_code=400
        )
    db.suppress_confirmations(tokens.email_hmac(email))
    cancelled = db.delete_pending_for_email(email)
    logger.info("RESULT: not-me suppression stored; pending cancelled=%d", cancelled)
    return templates.TemplateResponse(
        request, "not_me.html", _common_ctx(request, state="done")
    )


# === Unsubscribe: GET confirms, POST hard-deletes ===


@app.get("/unsubscribe", response_class=HTMLResponse)
def unsubscribe_get(
    request: Request, token: Annotated[str, Query()]
) -> HTMLResponse:
    """Confirmation page only. GET must not unsubscribe: mail link scanners
    and prefetchers follow GET links, so the deletion waits for a POST."""
    sub_id = tokens.read_unsubscribe_token(token)
    sub = db.get_subscriber_by_id(sub_id) if sub_id is not None else None
    if sub is None:
        return templates.TemplateResponse(
            request,
            "confirm_expired.html",
            _common_ctx(request),
            status_code=400,
        )
    return templates.TemplateResponse(
        request,
        "unsubscribe_confirm.html",
        _common_ctx(
            request,
            email=sub.email,
            unsubscribe_action=f"/unsubscribe?token={quote(token, safe='')}",
        ),
    )


@app.post("/unsubscribe", response_class=HTMLResponse)
def unsubscribe_post(
    request: Request, token: Annotated[str, Query()]
) -> HTMLResponse:
    """Delete the subscriber and all their data.

    Serves both the confirmation form and RFC 8058 one-click: the mailbox
    provider POSTs the List-Unsubscribe URI (token in the query string) with
    body `List-Unsubscribe=One-Click`. The body is not required, so the
    browser form needs no extra fields.
    """
    sub_id = tokens.read_unsubscribe_token(token)
    if sub_id is None or not db.purge_subscriber(sub_id):
        return templates.TemplateResponse(
            request,
            "confirm_expired.html",
            _common_ctx(request),
            status_code=400,
        )
    logger.info("RESULT: unsubscribed and purged id=%d", sub_id)
    return templates.TemplateResponse(
        request, "unsubscribed.html", _common_ctx(request)
    )


# === Manage subscription ===


@app.get("/manage", response_class=HTMLResponse)
def manage_get(
    request: Request, token: Annotated[str, Query()], saved: int = 0
) -> HTMLResponse:
    sub_id = tokens.read_manage_token(token)
    if sub_id is None:
        return templates.TemplateResponse(
            request,
            "confirm_expired.html",
            _common_ctx(request),
            status_code=400,
        )
    sub = db.get_subscriber_by_id(sub_id)
    if sub is None:  # purged after the link was issued
        return templates.TemplateResponse(
            request,
            "confirm_expired.html",
            _common_ctx(request),
            status_code=400,
        )
    unsub_token = tokens.make_unsubscribe_token(sub_id)
    return templates.TemplateResponse(
        request,
        "manage.html",
        _common_ctx(
            request,
            subscriber=sub,
            selected_codes=set(sub.categories),
            keywords_str=", ".join(sub.keywords),
            max_papers_value=sub.max_papers,
            form_error=None,
            grouped_categories=cats.grouped(),
            token=token,
            unsubscribe_url=f"{PUBLIC_BASE_URL}/unsubscribe?token={unsub_token}",
            saved=bool(saved),
        ),
    )


@app.post("/manage", response_class=HTMLResponse)
def manage_post(
    request: Request,
    token: Annotated[str, Query()],
    categories: Annotated[list[str], Form()] = [],  # noqa: B006  # FastAPI Form() default
    keywords: Annotated[str, Form()] = "",
    max_papers: Annotated[int, Form()] = 15,
) -> HTMLResponse:
    sub_id = tokens.read_manage_token(token)
    if sub_id is None:
        return templates.TemplateResponse(
            request,
            "confirm_expired.html",
            _common_ctx(request),
            status_code=400,
        )
    sub = db.get_subscriber_by_id(sub_id)
    if sub is None:
        return templates.TemplateResponse(
            request,
            "confirm_expired.html",
            _common_ctx(request),
            status_code=400,
        )
    valid_cats = cats.validate_codes(categories)
    max_p = max(1, min(int(max_papers), 30))
    if not valid_cats or len(valid_cats) > 20:
        form_error = (
            "Keep at least one arXiv category selected — "
            "or use the unsubscribe link below to cancel."
            if not valid_cats
            else f"Choose up to 20 categories (you have {len(valid_cats)} selected)."
        )
        unsub_token = tokens.make_unsubscribe_token(sub_id)
        return templates.TemplateResponse(
            request,
            "manage.html",
            _common_ctx(
                request,
                subscriber=sub,
                selected_codes=set(valid_cats),
                keywords_str=keywords,
                max_papers_value=max_p,
                form_error=form_error,
                grouped_categories=cats.grouped(),
                token=token,
                unsubscribe_url=f"{PUBLIC_BASE_URL}/unsubscribe?token={unsub_token}",
                saved=False,
            ),
            status_code=400,
        )
    kws = _parse_keywords(keywords)
    updated = db.update_subscription_for(sub_id, valid_cats, kws, max_p)
    if not updated:
        return templates.TemplateResponse(
            request,
            "confirm_expired.html",
            _common_ctx(request),
            status_code=400,
        )
    logger.info(
        "RESULT: manage update id=%d cats=%s kws=%s max=%d",
        sub_id, valid_cats, kws, max_p,
    )
    # Redirect via 303 a GET con saved=1 (PRG pattern)
    return RedirectResponse(url=f"/manage?token={token}&saved=1", status_code=303)


# === Legal pages ===


@app.get("/privacy", response_class=HTMLResponse)
def privacy_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request, "privacy.html", _common_ctx(request))


@app.get("/terms", response_class=HTMLResponse)
def terms_page(request: Request) -> HTMLResponse:
    return templates.TemplateResponse(request, "terms.html", _common_ctx(request))


# === Admin debug ===


# === Archive ===


_CATEGORY_NAMES: dict[str, str] = {}


def _category_name(code: str) -> str:
    """Lookup human-readable category name (cached)."""
    if not _CATEGORY_NAMES:
        for e in cats.load():
            _CATEGORY_NAMES[e["code"]] = e["name"]
    return _CATEGORY_NAMES.get(code, code)


@app.get("/archive", response_class=HTMLResponse)
def archive_index(request: Request) -> HTMLResponse:
    """Index general: lista de categorias con archive, agrupadas por arXiv group."""
    cats_with_counts = archive_repo.list_categories()
    grouped: dict[str, list[dict]] = {}
    catalog_lookup = {e["code"]: e for e in cats.load()}
    for code, n in cats_with_counts:
        entry = catalog_lookup.get(code, {"code": code, "name": code, "group": "Other"})
        group = entry["group"]
        grouped.setdefault(group, []).append(
            {"code": code, "name": entry["name"], "count": n}
        )
    return templates.TemplateResponse(
        request,
        "archive_index.html",
        _common_ctx(request, grouped_archive=grouped, total_categories=len(cats_with_counts)),
    )


@app.get("/archive/{category}", response_class=HTMLResponse)
def archive_category(request: Request, category: str) -> HTMLResponse:
    """Lista chronologica de ediciones para una categoria."""
    if not cats.is_valid_code(category):
        raise HTTPException(status_code=404, detail="unknown arXiv category")
    dates = archive_repo.list_editions(category)
    if not dates:
        # Categoria valida pero sin archive (aun)
        return templates.TemplateResponse(
            request,
            "archive_category.html",
            _common_ctx(
                request,
                category=category,
                category_name=_category_name(category),
                editions=[],
            ),
            status_code=200,
        )
    # Cargar preview (titulo paper #1) de cada edicion para listing
    editions = []
    for d in dates:
        ed = archive_repo.load_edition(category, d)
        if ed is None:
            continue
        editions.append(
            {
                "date": d,
                "issue": ed.issue,
                "paper_count": len(ed.papers),
                "first_title": ed.papers[0]["title"] if ed.papers else "",
            }
        )
    return templates.TemplateResponse(
        request,
        "archive_category.html",
        _common_ctx(
            request,
            category=category,
            category_name=_category_name(category),
            editions=editions,
        ),
    )


@app.get("/archive/{category}/feed.xml")
def archive_feed(category: str) -> Response:
    """Atom feed: ultimas N ediciones de la categoria."""
    if not cats.is_valid_code(category):
        raise HTTPException(status_code=404, detail="unknown arXiv category")
    base = PUBLIC_BASE_URL
    cat_name = _category_name(category)
    dates = archive_repo.list_editions(category, limit=20)
    entries: list[str] = []
    for d in dates:
        ed = archive_repo.load_edition(category, d)
        if ed is None:
            continue
        title = f"The Daily Abstract — {category} — {d}"
        permalink = f"{base}/archive/{category}/{d}"
        # Build a short HTML summary
        summary_lines = [f"<p>{len(ed.papers)} papers in {category} for {d}.</p><ol>"]
        for p in ed.papers[:10]:
            t = (
                (p.get("title") or "")
                .replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
            )
            arxiv_id = p.get("arxiv_id", "")
            summary_lines.append(
                f'<li>{t} — <a href="https://arxiv.org/abs/{arxiv_id}">arxiv:{arxiv_id}</a></li>'
            )
        summary_lines.append("</ol>")
        summary = "".join(summary_lines).replace("]]>", "]]&gt;")
        entries.append(
            f'<entry>\n'
            f'  <title>{title}</title>\n'
            f'  <link href="{permalink}"/>\n'
            f'  <id>{permalink}</id>\n'
            f'  <updated>{ed.generated_at or d + "T00:00:00Z"}</updated>\n'
            f'  <summary type="html"><![CDATA[{summary}]]></summary>\n'
            f'</entry>'
        )
    updated = dates[0] + "T00:00:00Z" if dates else "1970-01-01T00:00:00Z"
    feed_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<feed xmlns="http://www.w3.org/2005/Atom">\n'
        f'  <title>The Daily Abstract — {cat_name} ({category})</title>\n'
        f'  <link href="{base}/archive/{category}"/>\n'
        f'  <link rel="self" href="{base}/archive/{category}/feed.xml"/>\n'
        f'  <id>{base}/archive/{category}</id>\n'
        f'  <updated>{updated}</updated>\n'
        f'  <subtitle>Daily archive of new arXiv papers in {category}.</subtitle>\n'
        + "\n".join(entries)
        + '\n</feed>\n'
    )
    return Response(content=feed_xml, media_type="application/atom+xml")


@app.get("/archive/{category}/{date_str}", response_class=HTMLResponse)
def archive_edition(
    request: Request, category: str, date_str: str
) -> HTMLResponse:
    """Edicion completa: lista de papers para esa (categoria, fecha).

    IMPORTANTE: este route va DESPUES de /archive/{category}/feed.xml para
    que feed.xml no se interprete como {date_str}.
    """
    if not cats.is_valid_code(category):
        raise HTTPException(status_code=404, detail="unknown arXiv category")
    ed = archive_repo.load_edition(category, date_str)
    if ed is None:
        raise HTTPException(status_code=404, detail="edition not found")
    return templates.TemplateResponse(
        request,
        "archive_edition.html",
        _common_ctx(
            request,
            category=category,
            category_name=_category_name(category),
            date_str=ed.date_str,
            issue=ed.issue,
            papers=ed.papers,
        ),
    )


@app.get("/admin/subscribers", response_class=JSONResponse)
def list_subs_for_debug() -> list[dict]:
    """Endpoint debug: lista suscriptores activos. NO exponer en prod sin auth."""
    if os.environ.get("EXPOSE_ADMIN", "0") != "1":
        raise HTTPException(status_code=404, detail="not found")
    return [
        {
            "id": s.id,
            "email": s.email,
            "categories": s.categories,
            "keywords": s.keywords,
            "max_papers": s.max_papers,
        }
        for s in db.list_active()
    ]
