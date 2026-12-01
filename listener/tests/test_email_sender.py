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


def test_compose_reply_message_attaches_pdfs_and_renders_mixed_copy():
    papers = [
        {
            "number": 1,
            "title": "Attached Paper",
            "arxiv_id": "2611.00001",
            "authors": ["A1", "A2", "A3", "A4", "A5", "A6"],
            "delivery": "attached",
            "attachment_filename": "2611.00001.pdf",
            "license_label": "CC BY 4.0",
            "license_uri": "https://creativecommons.org/licenses/by/4.0/",
        },
        {
            "number": 2,
            "title": "Oversized Paper",
            "arxiv_id": "2611.00002",
            "authors": ["B1", "B2"],
            "delivery": "link",
            "link_reason": "too_large",
            "license_label": "CC0 1.0",
            "license_uri": "https://creativecommons.org/publicdomain/zero/1.0/",
        },
        {
            "number": 3,
            "title": "Non-CC Paper",
            "arxiv_id": "2611.00003",
            "delivery": "link",
            "link_reason": "license",
            "license_label": "arXiv non-exclusive license",
            "license_uri": None,
        },
    ]
    msg = email_sender.compose_reply_message(
        to_addr="ana@example.com",
        original_subject="The Daily Abstract No. 7 - cs.LG",
        papers=papers,
        attachments=[("2611.00001.pdf", b"%PDF-1.5\nbytes")],
    )

    atts = list(msg.iter_attachments())
    assert len(atts) == 1
    assert atts[0].get_filename() == "2611.00001.pdf"
    assert atts[0].get_content_type() == "application/pdf"
    assert atts[0].get_payload(decode=True) == b"%PDF-1.5\nbytes"

    text_body = msg.get_body(preferencelist=("plain",)).get_content()
    html_body = msg.get_body(preferencelist=("html",)).get_content()

    assert '<html lang="en">' in html_body
    assert "A1, A2, A3, A4, A5 et al." in text_body
    assert "A6" not in text_body
    assert "B1, B2" in html_body
    assert "Creative Commons license" in text_body
    assert "PDF attached" in html_body
    assert "PDF exceeds email size limit" in text_body
    assert 'href="https://creativecommons.org/licenses/by/4.0/"' in html_body
    assert "arXiv non-exclusive license" in html_body


def test_compose_reply_message_all_attached_copy():
    papers = [
        {
            "number": 1,
            "title": "Single CC Paper",
            "arxiv_id": "2611.00001",
            "delivery": "attached",
            "attachment_filename": "2611.00001.pdf",
            "license_label": "CC BY 4.0",
            "license_uri": "https://creativecommons.org/licenses/by/4.0/",
        }
    ]
    msg = email_sender.compose_reply_message(
        to_addr="ana@example.com",
        original_subject="The Daily Abstract No. 7 - cs.LG",
        papers=papers,
        attachments=[("2611.00001.pdf", b"%PDF-1.5\n")],
    )
    text_body = msg.get_body(preferencelist=("plain",)).get_content()
    assert "The PDF is attached below" in text_body
