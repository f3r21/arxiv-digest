"""Tests for honeypot and signed form_token anti-bot defense (#30)."""

import logging
import re

import pytest
from fastapi.testclient import TestClient

import db
import main
import tokens


@pytest.fixture
def bot_client(monkeypatch):
    sent: list[dict] = []

    def fake_send(to_addr, token, categories):
        sent.append({"to": to_addr, "token": token, "cats": categories})

    monkeypatch.setattr(main.email_outbound, "send_confirmation", fake_send)
    monkeypatch.setenv("REQUIRE_FORM_TOKEN", "1")
    monkeypatch.setenv("BOT_MIN_SUBMIT_SECONDS", "2")
    monkeypatch.setenv("BOT_MAX_FORM_AGE_SECONDS", "7200")
    return TestClient(main.app), sent


def _extract_form_token(html: str) -> str:
    m = re.search(r'<input[^>]*name="form_token"[^>]*value="([^"]*)"', html)
    assert m is not None, "form_token input not found in HTML"
    return m.group(1)


def _count_confirmation_sends() -> int:
    with db._conn() as c:
        return int(c.execute("SELECT COUNT(*) FROM confirmation_sends").fetchone()[0])


def test_get_form_renders_honeypot_and_form_token(bot_client):
    c, _ = bot_client
    r = c.get("/")
    assert r.status_code == 200
    assert 'class="hp-field"' in r.text
    assert 'name="website"' in r.text
    assert 'tabindex="-1"' in r.text
    assert 'autocomplete="new-password"' in r.text
    tok = _extract_form_token(r.text)
    assert tok
    status, _ = tokens.read_form_token_age(tok, max_age=7200)
    assert status == "ok"


def test_honeypot_triggered_fake_success_html_and_json(bot_client, caplog):
    c, sent = bot_client
    tok = tokens.make_form_token()
    with caplog.at_level(logging.WARNING, logger="subscriptions"):
        r_html = c.post(
            "/subscribe",
            headers={"Accept": "text/html"},
            data={
                "email": "bot1@example.com",
                "categories": ["cs.AI"],
                "website": "https://spam.example",
                "form_token": tok,
            },
            follow_redirects=False,
        )
        r_json = c.post(
            "/subscribe",
            data={
                "email": "bot2@example.com",
                "categories": ["cs.AI"],
                "website": "spam",
                "form_token": tok,
            },
        )
    assert r_html.status_code == 303
    assert r_html.headers["location"] == "/subscribe/sent"
    assert r_json.status_code == 202
    assert r_json.json()["status"] == "pending_confirmation"
    assert sent == []
    assert _count_confirmation_sends() == 0
    assert any("WARN: subscribe honeypot triggered" in rec.message for rec in caplog.records)


def test_missing_or_invalid_form_token_fake_success(bot_client, caplog):
    c, sent = bot_client
    with caplog.at_level(logging.WARNING, logger="subscriptions"):
        r_missing = c.post(
            "/subscribe",
            headers={"Accept": "text/html"},
            data={"email": "bot@example.com", "categories": ["cs.AI"]},
            follow_redirects=False,
        )
        r_bad = c.post(
            "/subscribe",
            data={
                "email": "bot2@example.com",
                "categories": ["cs.AI"],
                "form_token": "tampered.token.sig",
            },
        )
    assert r_missing.status_code == 303
    assert r_missing.headers["location"] == "/subscribe/sent"
    assert r_bad.status_code == 202
    assert sent == []
    assert _count_confirmation_sends() == 0
    assert any("WARN: subscribe invalid form_token" in rec.message for rec in caplog.records)


def test_expired_form_token_returns_400_with_fresh_token(bot_client, monkeypatch):
    c, sent = bot_client
    tok = tokens.make_form_token()
    monkeypatch.setattr(tokens, "read_form_token_age", lambda _t, max_age: ("expired", None))

    r = c.post(
        "/subscribe",
        headers={"Accept": "text/html"},
        data={"email": "alice@example.com", "categories": ["cs.AI"], "form_token": tok},
    )
    assert r.status_code == 400
    assert "This form expired — please submit again." in r.text
    fresh = _extract_form_token(r.text)
    assert fresh
    assert sent == []
    assert _count_confirmation_sends() == 0


def test_too_fast_submit_returns_400_with_fresh_token(bot_client, monkeypatch):
    c, sent = bot_client
    tok = tokens.make_form_token()
    monkeypatch.setattr(tokens, "read_form_token_age", lambda _t, max_age: ("ok", 0.5))

    r = c.post(
        "/subscribe",
        headers={"Accept": "text/html"},
        data={"email": "alice@example.com", "categories": ["cs.AI"], "form_token": tok},
    )
    assert r.status_code == 400
    assert "Please wait a moment and submit again." in r.text
    fresh = _extract_form_token(r.text)
    assert fresh
    assert sent == []
    assert _count_confirmation_sends() == 0


def test_valid_form_token_after_min_delay_succeeds(bot_client, monkeypatch):
    c, sent = bot_client
    tok = tokens.make_form_token()
    monkeypatch.setattr(tokens, "read_form_token_age", lambda _t, max_age: ("ok", 5.0))

    r = c.post(
        "/subscribe",
        data={"email": "alice@example.com", "categories": ["cs.AI"], "form_token": tok},
    )
    assert r.status_code == 202
    assert len(sent) == 1
    assert sent[0]["to"] == "alice@example.com"
