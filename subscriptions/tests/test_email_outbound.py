"""Tests for email_outbound and _send_confirmation_email: autoescape, TLS, PII logs, surgical cleanup."""

import logging
import smtplib
import ssl

import db
import email_outbound
import main
import tokens


def _extract_bodies(msg) -> tuple[str, str]:
    text_part = msg.get_body(preferencelist=("plain",))
    html_part = msg.get_body(preferencelist=("html",))
    assert text_part is not None
    assert html_part is not None
    return text_part.get_content(), html_part.get_content()


def test_confirmation_email_html_escapes_while_text_keeps_raw(monkeypatch):
    sent = []

    class RecordingSMTP:
        def __init__(self, host, port, timeout=None):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def send_message(self, msg):
            sent.append(msg)

    monkeypatch.setattr(email_outbound.smtplib, "SMTP", RecordingSMTP)
    monkeypatch.setattr(email_outbound, "SMTP_USE_TLS", False)
    monkeypatch.setattr(email_outbound, "SMTP_USER", "")

    raw_email = "user+<script>alert(1)</script>@example.com"
    raw_cats = ["cs.LG", "<script>alert(1)</script>"]

    email_outbound.send_confirmation(raw_email, "tok-123", raw_cats)

    assert len(sent) == 1
    text_body, html_body = _extract_bodies(sent[0])

    assert "<script>alert(1)</script>" not in html_body
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_body

    assert "<script>alert(1)</script>" in text_body
    assert "&lt;script&gt;" not in text_body


def test_starttls_passes_verified_ssl_context_when_tls_enabled(monkeypatch):
    starttls_contexts = []

    class RecordingSMTP:
        def __init__(self, host, port, timeout=None):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def starttls(self, context=None):
            starttls_contexts.append(context)

        def login(self, user, password):
            pass

        def send_message(self, msg):
            pass

    monkeypatch.setattr(email_outbound.smtplib, "SMTP", RecordingSMTP)
    monkeypatch.setattr(email_outbound, "SMTP_USE_TLS", True)
    monkeypatch.setattr(email_outbound, "SMTP_USER", "")

    email_outbound.send_confirmation("alice@example.com", "tok-123", ["cs.DC"])

    assert len(starttls_contexts) == 1
    ctx = starttls_contexts[0]
    assert isinstance(ctx, ssl.SSLContext)
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.check_hostname is True


def test_send_confirmation_success_logs_omit_subscriber_email(monkeypatch, caplog):
    class RecordingSMTP:
        def __init__(self, host, port, timeout=None):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def send_message(self, msg):
            pass

    monkeypatch.setattr(email_outbound.smtplib, "SMTP", RecordingSMTP)
    monkeypatch.setattr(email_outbound, "SMTP_USE_TLS", False)
    monkeypatch.setattr(email_outbound, "SMTP_USER", "")

    secret_email = "pii-secret@example.com"
    with caplog.at_level(logging.INFO, logger="subscriptions"):
        email_outbound.send_confirmation(secret_email, "tok-123", ["cs.DC"])

    assert secret_email not in caplog.text


def test_send_confirmation_email_smtp_failure_redacts_pii_and_keeps_older_pending(
    monkeypatch, caplog
):
    email = "alice@example.com"
    # Earlier confirmation attempt has a distinct token hash (different timestamp/nonce).
    older_hash = tokens.hash_token("older-confirm-token-from-earlier-attempt")
    db.store_pending(older_hash, email, {"categories": ["cs.DC"], "keywords": [], "max_papers": 4})

    decision = db.reserve_confirmation_send(tokens.email_hmac(email), daily_cap=10)
    assert decision.allowed and decision.send_id is not None

    class FailingSMTP:
        def __init__(self, host, port, timeout=None):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def send_message(self, msg):
            raise smtplib.SMTPRecipientsRefused({email: (550, f"5.1.1 {email} rejected".encode())})

    monkeypatch.setattr(email_outbound.smtplib, "SMTP", FailingSMTP)
    monkeypatch.setattr(email_outbound, "SMTP_USE_TLS", False)
    monkeypatch.setattr(email_outbound, "SMTP_USER", "")

    with caplog.at_level(logging.INFO, logger="subscriptions"):
        main._send_confirmation_email(
            email,
            {"categories": ["cs.AI"], "keywords": ["rl"], "max_papers": 8},
            ["cs.AI"],
            decision.send_id,
        )

    # No raw subscriber email in any log line (including SMTP error logs).
    assert email not in caplog.text
    assert "<redacted>" in caplog.text

    # Surgical cleanup: older valid pending row for the same email survives,
    # while only the failed attempt's row was deleted.
    older = db.pop_pending(older_hash)
    assert older is not None
    assert older["email"] == email
    assert older["payload"]["categories"] == ["cs.DC"]
