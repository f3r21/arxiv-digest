"""Tests for listener.email_sender: TLS verification and HTML autoescape."""

import ssl

import email_sender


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

    monkeypatch.setattr(email_sender.smtplib, "SMTP", RecordingSMTP)
    monkeypatch.setattr(email_sender, "SMTP_USE_TLS", True)
    monkeypatch.setattr(email_sender, "SMTP_USER", "")

    email_sender.send_reply(
        to_addr="ana@example.com",
        original_subject="The Daily Abstract No. 7 - cs.LG",
        papers=[{"number": 1, "title": "Paper", "arxiv_id": "2611.00001"}],
    )

    assert len(starttls_contexts) == 1
    ctx = starttls_contexts[0]
    assert isinstance(ctx, ssl.SSLContext)
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.check_hostname is True


def test_reply_html_escapes_paper_title_while_text_keeps_raw(monkeypatch):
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

    monkeypatch.setattr(email_sender.smtplib, "SMTP", RecordingSMTP)
    monkeypatch.setattr(email_sender, "SMTP_USE_TLS", False)
    monkeypatch.setattr(email_sender, "SMTP_USER", "")

    email_sender.send_reply(
        to_addr="ana@example.com",
        original_subject="The Daily Abstract No. 7 - cs.LG",
        papers=[
            {
                "number": 1,
                "title": "Paper <script>alert(1)</script> x < y",
                "arxiv_id": "2611.00001",
            }
        ],
    )

    msg = sent[0]
    text_body = msg.get_body(preferencelist=("plain",)).get_content()
    html_body = msg.get_body(preferencelist=("html",)).get_content()

    assert "<script>alert(1)</script>" not in html_body
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_body
    assert "x &lt; y" in html_body
    assert "<script>alert(1)</script>" in text_body
    assert "x < y" in text_body
