"""SMTP saliente para confirmacion y welcome. Reusa envs SMTP_* del stack."""

import logging
import os
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path

import tokens
from jinja2 import Environment, FileSystemLoader, select_autoescape
from mailer import Mailer, SmtpConfig, SmtpMailer

logger = logging.getLogger("subscriptions")

SMTP_HOST = os.environ.get("SMTP_HOST", "mailhog")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "1025"))
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASS = os.environ.get("SMTP_PASS", "")
SMTP_USE_TLS = os.environ.get("SMTP_USE_TLS", "0") == "1"
FROM_ADDR = os.environ.get("FROM_ADDR", "arxiv-digest@local")
PUBLIC_BASE_URL = os.environ.get("PUBLIC_BASE_URL", "http://localhost:8000").rstrip("/")

TEMPLATES_DIR = Path(__file__).parent / "templates"

_env = Environment(
    loader=FileSystemLoader(str(TEMPLATES_DIR)),
    autoescape=select_autoescape(
        enabled_extensions=("html", "xml"),
        default_for_string=True,
    ),
)


def compose_confirmation_message(
    to_addr: str,
    token: str,
    categories: list[str],
    *,
    from_addr: str | None = None,
    public_base_url: str | None = None,
) -> EmailMessage:
    resolved_from = FROM_ADDR if from_addr is None else from_addr
    resolved_base = PUBLIC_BASE_URL if public_base_url is None else public_base_url.rstrip("/")
    confirm_url = f"{resolved_base}/confirm?token={token}"
    not_me_url = f"{resolved_base}/not-me?token={tokens.make_not_me_token(to_addr)}"
    ctx = {
        "confirm_url": confirm_url,
        "not_me_url": not_me_url,
        "categories": categories,
        "email": to_addr,
    }
    text_body = _env.get_template("email_confirm.txt").render(**ctx)
    html_body = _env.get_template("email_confirm.html").render(**ctx)
    msg = EmailMessage()
    msg["From"] = resolved_from
    msg["To"] = to_addr
    msg["Subject"] = "Confirma tu suscripcion al arXiv Daily"
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")
    return msg


def _send(
    to_addr: str,
    subject: str,
    text_body: str,
    html_body: str,
    *,
    mailer: Mailer | None = None,
) -> None:
    msg = EmailMessage()
    msg["From"] = FROM_ADDR
    msg["To"] = to_addr
    msg["Subject"] = subject
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")
    if mailer is not None:
        mailer.send(msg)
    else:
        with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=15) as s:
            if SMTP_USE_TLS:
                s.starttls(context=ssl.create_default_context())
            if SMTP_USER:
                s.login(SMTP_USER, SMTP_PASS)
            s.send_message(msg)
    logger.info("RESULT: confirmation email sent")


def send_confirmation(
    to_addr: str,
    token: str,
    categories: list[str],
    *,
    mailer: Mailer | None = None,
) -> None:
    msg = compose_confirmation_message(to_addr, token, categories)
    if mailer is not None:
        mailer.send(msg)
        logger.info("RESULT: confirmation email sent")
        return
    confirm_url = f"{PUBLIC_BASE_URL}/confirm?token={token}"
    not_me_url = f"{PUBLIC_BASE_URL}/not-me?token={tokens.make_not_me_token(to_addr)}"
    ctx = {
        "confirm_url": confirm_url,
        "not_me_url": not_me_url,
        "categories": categories,
        "email": to_addr,
    }
    text_body = _env.get_template("email_confirm.txt").render(**ctx)
    html_body = _env.get_template("email_confirm.html").render(**ctx)
    _send(to_addr, "Confirma tu suscripcion al arXiv Daily", text_body, html_body)


def make_default_mailer() -> SmtpMailer:
    """Build an SmtpMailer from environment configuration."""
    return SmtpMailer(SmtpConfig.from_env())
