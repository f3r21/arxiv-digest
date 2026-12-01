"""Envia el digest por SMTP, personalizado por suscriptor."""

import logging
import os
import re
import smtplib
import ssl
import textwrap
from dataclasses import dataclass
from datetime import UTC, date, datetime
from email.message import EmailMessage
from email.utils import parseaddr
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode

from archive_writer import edition_url
from jinja2 import Environment, FileSystemLoader, select_autoescape
from mailer import Mailer, SmtpConfig, SmtpMailer
from summary import extract_summary
from tokens import build_manage_url, build_unsubscribe_url

logger = logging.getLogger("digest")

SMTP_HOST = os.environ.get("SMTP_HOST", "mailhog")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "1025"))
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASS = os.environ.get("SMTP_PASS", "")
SMTP_USE_TLS = os.environ.get("SMTP_USE_TLS", "0") == "1"
FROM_ADDR = os.environ.get("FROM_ADDR", "arxiv-digest@local")
REPLY_TO = os.environ.get("REPLY_TO", "").strip()
SUBSCRIPTIONS_DOMAIN = os.environ.get("SUBSCRIPTIONS_DOMAIN", "localhost").strip()
PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/")
TEMPLATES_DIR = Path(__file__).parent / "templates"

# Singleton Jinja env: NO recrear por send (perf con N suscriptores)
_env = Environment(
    loader=FileSystemLoader(str(TEMPLATES_DIR)),
    autoescape=select_autoescape(
        enabled_extensions=("html", "xml"),
        default_for_string=True,
    ),
)


def _wrap_abstract(abstract: str, width: int = 68) -> str:
    wrapped = textwrap.fill(abstract, width=width)
    return textwrap.indent(wrapped, "    ")


def _authors_short(authors: list[str], max_visible: int = 3) -> str:
    """First N authors + 'et al.' si hay más. 'A. Vaswani, N. Shazeer, N. Parmar et al.'"""
    if not authors:
        return ""
    if len(authors) <= max_visible:
        return ", ".join(authors)
    return ", ".join(authors[:max_visible]) + " et al."


_SAFE_MAILTO_ADDR_RE = re.compile(
    r"^[^@\s<>,;?&#\"'\\/\x00-\x1f\x7f]+@[^@\s<>,;?&#\"'\\/\x00-\x1f\x7f]+$"
)


def _extract_safe_mailto_addr(reply_to: str) -> str | None:
    """Validate and return bare email address for mailto:, or None if unsafe/empty."""
    if not reply_to or "\r" in reply_to or "\n" in reply_to or "\x00" in reply_to:
        return None
    _, addr = parseaddr(reply_to)
    addr = addr.strip()
    if not _SAFE_MAILTO_ADDR_RE.fullmatch(addr):
        return None
    return addr


def build_paper_mailto(reply_to: str, issue: int, paper_index: int) -> str | None:
    """Build a safe mailto: URI requesting one paper index for an issue."""
    addr = _extract_safe_mailto_addr(reply_to)
    if addr is None:
        return None
    if isinstance(issue, bool) or not isinstance(issue, int) or issue < 1:
        return None
    if isinstance(paper_index, bool) or not isinstance(paper_index, int) or paper_index < 1:
        return None
    subject = f"Re: The Daily Abstract No. {issue}"
    body = str(paper_index)
    query = urlencode({"subject": subject, "body": body}, quote_via=quote)
    return f"mailto:{quote(addr, safe='@.+_-')}?{query}"


_env.filters["wrap_abstract"] = _wrap_abstract
_env.filters["authors_short"] = _authors_short
_env.filters["extract_summary"] = extract_summary
_env.globals["mailto_paper"] = build_paper_mailto


@dataclass(frozen=True)
class SubscriberView:
    """Subset minimo que el sender necesita; lo pasa el orquestador."""

    id: int
    email: str
    categories: list[str]


def compose_digest_message(
    subscriber: SubscriberView,
    papers: list[dict[str, Any]],
    issue: int,
    *,
    omitted: int = 0,
    from_addr: str | None = None,
    reply_to: str | None = None,
    subscriptions_domain: str | None = None,
    public_base_url: str | None = None,
    unsubscribe_url: str | None = None,
    manage_url: str | None = None,
) -> EmailMessage:
    """Render and compose the EmailMessage for one subscriber."""
    resolved_from = FROM_ADDR if from_addr is None else from_addr
    resolved_reply_to = REPLY_TO if reply_to is None else reply_to
    resolved_domain = (
        SUBSCRIPTIONS_DOMAIN if subscriptions_domain is None else subscriptions_domain
    )
    resolved_base_url = PUBLIC_BASE_URL if public_base_url is None else public_base_url
    resolved_unsub = (
        build_unsubscribe_url(subscriber.id)
        if unsubscribe_url is None
        else unsubscribe_url
    )
    resolved_manage = (
        build_manage_url(subscriber.id) if manage_url is None else manage_url
    )
    utc_date_iso = datetime.now(UTC).date().isoformat()
    primary_cat = subscriber.categories[0] if subscriber.categories else ""
    context = {
        "date": date.today().strftime("%A, %d %b %Y"),  # weekday + date editorial
        "date_iso": date.today().isoformat(),  # for read time / archive links
        "papers": papers,
        "omitted": max(0, omitted),
        "category_label": ", ".join(subscriber.categories),
        "primary_category": primary_cat,
        "issue": issue,
        "reply_to": resolved_reply_to,
        "subscriber_email": subscriber.email,
        "unsubscribe_url": resolved_unsub,
        "manage_url": resolved_manage,
        "view_in_browser_url": edition_url(resolved_base_url, primary_cat, utc_date_iso),
        "read_time_min": max(1, min(len(papers), 3) * 3 + max(0, len(papers) - 3)),
    }
    text_body = _env.get_template("digest.txt").render(**context)
    html_body = _env.get_template("digest.html").render(**context)
    msg = EmailMessage()
    msg["From"] = resolved_from
    msg["To"] = subscriber.email
    if resolved_reply_to:
        msg["Reply-To"] = resolved_reply_to
    msg["Subject"] = (
        f"The Daily Abstract No. {issue} - {date.today().isoformat()} - "
        f"{len(papers)} papers"
    )
    msg["List-Id"] = f"The Daily Abstract <digest.{resolved_domain}>"
    # HTTPS one-click only (RFC 8058). No mailto: nothing reads that mailbox,
    # and the subject would expose the sequential subscriber id.
    msg["List-Unsubscribe"] = f"<{resolved_unsub}>"
    msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")
    return msg


def send_digest_to(
    subscriber: SubscriberView,
    papers: list[dict[str, Any]],
    issue: int,
    *,
    mailer: Mailer | None = None,
    omitted: int = 0,
) -> None:
    """Renderiza y envia el digest a un solo suscriptor."""
    msg = compose_digest_message(subscriber, papers, issue, omitted=omitted)
    if mailer is not None:
        mailer.send(msg)
    else:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=20) as s:
            if SMTP_USE_TLS:
                s.starttls(context=ssl.create_default_context())
            if SMTP_USER:
                s.login(SMTP_USER, SMTP_PASS)
            s.send_message(msg)
    logger.info(
        "RESULT: email sent to sub id=%d with %d papers (No. %d)",
        subscriber.id, len(papers), issue,
    )


def make_default_mailer() -> SmtpMailer:
    """Build an SmtpMailer from environment configuration."""
    return SmtpMailer(SmtpConfig.from_env())
