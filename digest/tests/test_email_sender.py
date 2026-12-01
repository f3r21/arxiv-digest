"""Tests for email_sender: HTML autoescape, TLS verification, and UTC browser links."""

import ssl
from datetime import UTC, date, datetime

import email_sender


def _extract_bodies(msg) -> tuple[str, str]:
    text_part = msg.get_body(preferencelist=("plain",))
    html_part = msg.get_body(preferencelist=("html",))
    assert text_part is not None
    assert html_part is not None
    return text_part.get_content(), html_part.get_content()


def test_html_escapes_untrusted_paper_fields_while_text_keeps_raw(monkeypatch):
    sent = []

    class RecordingSMTP:
        def __init__(self, host, port, timeout=None):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def starttls(self, context=None):
            pass

        def login(self, user, password):
            pass

        def send_message(self, msg):
            sent.append(msg)

    monkeypatch.setattr(email_sender.smtplib, "SMTP", RecordingSMTP)
    monkeypatch.setattr(email_sender, "SMTP_USE_TLS", False)
    monkeypatch.setattr(email_sender, "SMTP_USER", "")

    papers = [
        {
            "arxiv_id": "2611.00001",
            "title": "Pick <script>alert(1)</script> when x < y",
            "abstract": "Abstract <script>alert(1)</script> with x < y & z.",
            "authors": ["Alice <script>alert(1)</script>"],
            "match_reason": "kw:<script>alert(1)</script>, x < y",
        },
        {
            "arxiv_id": "2611.00002",
            "title": "Second <script>alert(1)</script> bound x < y",
            "abstract": "Second abstract <script>alert(1)</script> for x < y.",
            "authors": ["Bob x < y"],
            "match_reason": "tag:<script>alert(1)</script>",
        },
    ]
    sub = email_sender.SubscriberView(
        id=1,
        email="reader@example.com",
        categories=["cs.LG", "cs.AI"],
    )

    email_sender.send_digest_to(sub, papers, issue=42)

    assert len(sent) == 1
    text_body, html_body = _extract_bodies(sent[0])

    # HTML autoescaping neutralizes <script> and raw '<' across Editor's Pick and list items.
    assert "<script>alert(1)</script>" not in html_body
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_body
    assert "x &lt; y" in html_body
    # Multi-category header renders cleanly via template loop without |safe.
    assert "cs.LG &middot; cs.AI" in html_body

    # Plain-text alternative keeps raw characters (no HTML entity escaping).
    assert "<script>alert(1)</script>" in text_body
    assert "x < y" in text_body
    assert "&lt;script&gt;" not in text_body


def test_multi_category_header_escapes_html_characters(monkeypatch):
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

    sub = email_sender.SubscriberView(
        id=1,
        email="reader@example.com",
        categories=["cs.LG", "<img src=x onerror=alert(1)>"],
    )
    papers = [
        {
            "arxiv_id": "2611.00001",
            "title": "Clean Paper",
            "abstract": "Clean abstract.",
            "authors": ["A. Author"],
            "match_reason": "categoria",
        }
    ]

    email_sender.send_digest_to(sub, papers, issue=1)

    _, html_body = _extract_bodies(sent[0])
    assert "<img src=x" not in html_body
    assert "cs.LG &middot; &lt;img src=x onerror=alert(1)&gt;" in html_body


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

    sub = email_sender.SubscriberView(id=1, email="a@example.com", categories=["cs.DC"])
    email_sender.send_digest_to(
        sub,
        [
            {
                "arxiv_id": "2611.00001",
                "title": "T",
                "abstract": "A",
                "authors": ["Auth"],
                "match_reason": "categoria",
            }
        ],
        issue=1,
    )

    assert len(starttls_contexts) == 1
    ctx = starttls_contexts[0]
    assert isinstance(ctx, ssl.SSLContext)
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.check_hostname is True


def test_view_in_browser_url_uses_utc_date_when_local_date_is_behind(monkeypatch):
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

    class FakeDate:
        @staticmethod
        def today():
            return date(2026, 11, 30)

    class FakeDateTime:
        @staticmethod
        def now(tz=None):
            assert tz == UTC
            # Local date is 2026-11-30 (e.g. UTC-5 at 21:30), UTC is already 2026-12-01.
            return datetime(2026, 12, 1, 2, 30, tzinfo=UTC)

    monkeypatch.setattr(email_sender.smtplib, "SMTP", RecordingSMTP)
    monkeypatch.setattr(email_sender, "SMTP_USE_TLS", False)
    monkeypatch.setattr(email_sender, "SMTP_USER", "")
    monkeypatch.setattr(email_sender, "PUBLIC_BASE_URL", "https://digest.example")
    monkeypatch.setattr(email_sender, "date", FakeDate)
    monkeypatch.setattr(email_sender, "datetime", FakeDateTime)

    sub = email_sender.SubscriberView(id=1, email="a@example.com", categories=["cs.LG", "cs.AI"])
    email_sender.send_digest_to(
        sub,
        [
            {
                "arxiv_id": "2611.00001",
                "title": "T",
                "abstract": "A",
                "authors": ["Auth"],
                "match_reason": "categoria",
            }
        ],
        issue=5,
    )

    text_body, html_body = _extract_bodies(sent[0])
    expected_url = "https://digest.example/archive/cs.LG/2026-12-01"
    assert expected_url in html_body
    assert expected_url in text_body
    assert "/archive/cs.LG/2026-11-30" not in html_body


def test_compose_and_send_render_omitted_count(monkeypatch):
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

    sub = email_sender.SubscriberView(id=1, email="a@example.com", categories=["cs.DC"])
    papers = [
        {
            "arxiv_id": "2611.00001",
            "title": "T",
            "abstract": "A",
            "authors": ["Auth"],
            "match_reason": "categoria",
        }
    ]

    msg_zero = email_sender.compose_digest_message(sub, papers, issue=1, omitted=-2)
    txt_zero, html_zero = _extract_bodies(msg_zero)
    assert "papers omitidos" not in txt_zero
    assert "papers omitidos" not in html_zero

    email_sender.send_digest_to(sub, papers, issue=2, omitted=5)
    txt_five, html_five = _extract_bodies(sent[0])
    assert "(+ 5 papers omitidos.)" in txt_five
    assert "+ 5 papers omitidos." in html_five


def test_build_paper_mailto_validation_and_encoding():
    uri = email_sender.build_paper_mailto("Digest <reply@example.com>", issue=12, paper_index=4)
    expected = (
        "mailto:reply@example.com?subject=Re%3A%20The%20Daily%20Abstract%20No.%2012&body=4"
    )
    assert uri == expected
    assert "+" not in uri.split("?", 1)[1]

    assert email_sender.build_paper_mailto("", issue=12, paper_index=1) is None
    assert email_sender.build_paper_mailto("bad\r\n@example.com", issue=12, paper_index=1) is None
    assert email_sender.build_paper_mailto("bad\x00@example.com", issue=12, paper_index=1) is None
    assert email_sender.build_paper_mailto("not-an-email", issue=12, paper_index=1) is None
    assert email_sender.build_paper_mailto("reply@example.com", issue=0, paper_index=1) is None
    assert email_sender.build_paper_mailto("reply@example.com", issue=True, paper_index=1) is None  # type: ignore[arg-type]
    assert email_sender.build_paper_mailto("reply@example.com", issue=1, paper_index=0) is None
    assert email_sender.build_paper_mailto("reply@example.com", issue=1, paper_index=False) is None  # type: ignore[arg-type]


def test_digest_layout_top3_vs_compact_and_conditional_mailto():
    sub = email_sender.SubscriberView(id=1, email="a@example.com", categories=["cs.LG"])
    papers = [
        {
            "arxiv_id": f"2611.0000{i}",
            "title": f"Paper {i}",
            "abstract": f"First sentence {i}. Full tail only for top3 {i}.",
            "authors": ["Alice"],
            "match_reason": "categoria",
            **({"summary": f"Compact summary {i}."} if i >= 4 else {}),
        }
        for i in range(1, 6)
    ]

    msg_with_reply = email_sender.compose_digest_message(
        sub, papers, issue=7, reply_to="reply@example.com"
    )
    txt, html = _extract_bodies(msg_with_reply)

    assert "Más hoy" in html
    assert "MÁS HOY" in txt
    assert "Full tail only for top3 1." in html
    assert "Full tail only for top3 3." in html
    assert "Full tail only for top3 4." not in html
    assert "Compact summary 4." in html
    assert "Compact summary 5." in html
    assert "Full tail only for top3 4." not in txt
    assert "Compact summary 4." in txt
    assert "~11 min de lectura" in html  # 3*3 + 2*1 = 11

    assert "Pedir PDF (#1)" in html
    assert "Pedir PDF (#5)" in html
    expected_href = (
        "mailto:reply@example.com?subject=Re%3A%20The%20Daily%20Abstract%20No.%207&amp;body=4"
    )
    assert expected_href in html
    assert "pedir todos" not in html.lower()

    # Empty REPLY_TO hides mailto links cleanly
    msg_no_reply = email_sender.compose_digest_message(sub, papers[:2], issue=7, reply_to="")
    _, html_no_reply = _extract_bodies(msg_no_reply)
    assert "mailto:" not in html_no_reply
    assert "Pedir PDF" not in html_no_reply
    assert "Más hoy" not in html_no_reply
