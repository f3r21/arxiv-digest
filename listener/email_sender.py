"""Sends the reply email: editorial HTML plus a plain-text alternative, links only."""

import os
import re
import smtplib
import ssl
from email.message import EmailMessage
from pathlib import Path
from typing import Any

from jinja2 import Environment, FileSystemLoader, select_autoescape
from mailer import Mailer, SmtpConfig, SmtpMailer

SMTP_HOST = os.environ.get("SMTP_HOST", "mailhog")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "1025"))
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASS = os.environ.get("SMTP_PASS", "")
SMTP_USE_TLS = os.environ.get("SMTP_USE_TLS", "0") == "1"
FROM_ADDR = os.environ.get("FROM_ADDR", "arxiv-digest@local")
REPLY_TO = os.environ.get("REPLY_TO", "").strip()
SUBSCRIPTIONS_DOMAIN = os.environ.get("SUBSCRIPTIONS_DOMAIN", "localhost").strip()
TEMPLATES_DIR = Path(__file__).parent / "templates"

# Module-level Jinja env, reused across sends. Titles come from arXiv and often
# contain < and &, so HTML templates are escaped; reply.txt stays raw.
_env = Environment(
    loader=FileSystemLoader(str(TEMPLATES_DIR)),
    autoescape=select_autoescape(["html"]),
)


def _pretty_numbers(nums: list[int]) -> str:
    """Format [1] -> 'paper 1'; [1,3] -> 'papers 1 and 3'; [1,2,3] -> 'papers 1, 2, and 3'."""
    if not nums:
        return ""
    if len(nums) == 1:
        return f"paper {nums[0]}"
    if len(nums) == 2:
        return f"papers {nums[0]} and {nums[1]}"
    return "papers " + ", ".join(str(n) for n in nums[:-1]) + f", and {nums[-1]}"


def _extract_issue_num(subject: str) -> str | None:
    """Extract '7' from the subject 'The Daily Abstract No. 7 - ...'."""
    m = re.search(r"No\.\s*(\d+)", subject)
    return m.group(1) if m else None


def compose_reply_message(
    to_addr: str,
    original_subject: str,
    papers: list[dict[str, Any]],
    manage_url: str | None = None,
    unsubscribe_url: str | None = None,
    *,
    from_addr: str | None = None,
    reply_to: str | None = None,
    subscriptions_domain: str | None = None,
) -> EmailMessage:
    """Compose the reply EmailMessage listing each paper with its arXiv abs and PDF links."""
    resolved_from = FROM_ADDR if from_addr is None else from_addr
    resolved_reply_to = REPLY_TO if reply_to is None else reply_to
    resolved_domain = (
        SUBSCRIPTIONS_DOMAIN if subscriptions_domain is None else subscriptions_domain
    )
    # The inbound subject is untrusted: a decoded CR/LF would make EmailMessage
    # reject the header (or, elsewhere, inject one), so fold it onto one line.
    subject_clean = " ".join(original_subject.split())
    subject_clean = subject_clean.replace("Re: ", "").replace("RE: ", "")
    noun = "paper" if len(papers) == 1 else "papers"
    subject = f"Re: {subject_clean} — {len(papers)} {noun}"

    context = {
        "numbers_pretty": _pretty_numbers([p["number"] for p in papers]),
        "papers": papers,
        "issue_num": _extract_issue_num(original_subject),
        "manage_url": manage_url,
        "unsubscribe_url": unsubscribe_url,
    }
    text_body = _env.get_template("reply.txt").render(**context)
    html_body = _env.get_template("reply.html").render(**context)

    msg = EmailMessage()
    msg["From"] = resolved_from
    msg["To"] = to_addr
    if resolved_reply_to:
        msg["Reply-To"] = resolved_reply_to
    msg["Subject"] = subject
    if unsubscribe_url:
        msg["List-Id"] = f"The Daily Abstract <digest.{resolved_domain}>"
        msg["List-Unsubscribe"] = f"<{unsubscribe_url}>"
        msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")
    return msg


def send_reply(
    to_addr: str,
    original_subject: str,
    papers: list[dict[str, Any]],
    manage_url: str | None = None,
    unsubscribe_url: str | None = None,
    *,
    mailer: Mailer | None = None,
) -> None:
    """Compose and send the reply listing each paper with its arXiv abs and PDF links."""
    msg = compose_reply_message(
        to_addr=to_addr,
        original_subject=original_subject,
        papers=papers,
        manage_url=manage_url,
        unsubscribe_url=unsubscribe_url,
    )
    if mailer is not None:
        mailer.send(msg)
        return
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=20) as s:
        if SMTP_USE_TLS:
            s.starttls(context=ssl.create_default_context())
        if SMTP_USER:
            s.login(SMTP_USER, SMTP_PASS)
        s.send_message(msg)


def make_default_mailer() -> SmtpMailer:
    """Build an SmtpMailer from environment configuration."""
    return SmtpMailer(SmtpConfig.from_env())
