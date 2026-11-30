"""Tests for /manage UX and /subscribe content-negotiation."""

import re

import pytest
from fastapi.testclient import TestClient

import db
import main
import tokens


TWENTY_ONE_CATS = [
    "cs.AI", "cs.DC", "cs.LG", "cs.CL", "cs.CR", "cs.CV",
    "cs.DB", "cs.DS", "cs.GT", "cs.HC", "cs.IT", "cs.LO",
    "cs.NE", "cs.NI", "cs.OS", "cs.PL", "cs.RO", "cs.SC",
    "cs.SE", "cs.SI", "cs.SY",
]


@pytest.fixture
def client(monkeypatch):
    sent: list[dict] = []

    def fake_send(to_addr, token, categories):
        sent.append({"to": to_addr, "token": token, "cats": categories})

    monkeypatch.setattr(main.email_outbound, "send_confirmation", fake_send)
    return TestClient(main.app), sent


# === /manage UX ===


def test_manage_renders_confirmed_at_date_not_placeholder(client):
    c, _ = client
    sub_id = db.insert_subscriber("reader@example.com", ["cs.DC", "cs.AI"], ["llm"], 5)
    sub = db.get_subscriber_by_id(sub_id)
    assert sub is not None and sub.confirmed_at is not None

    token = tokens.make_manage_token(sub_id)
    r = c.get(f"/manage?token={token}")

    assert r.status_code == 200
    assert f"subscribed {sub.confirmed_at[:10]}" in r.text
    assert "subscribed —" not in r.text


def test_manage_saved_query_renders_banner(client):
    c, _ = client
    sub_id = db.insert_subscriber("reader@example.com", ["cs.DC"], [], 5)
    token = tokens.make_manage_token(sub_id)

    r = c.get(f"/manage?token={token}&saved=1")

    assert r.status_code == 200
    assert 'id="manage-banner"' in r.text
    assert "Changes saved." in r.text


def test_manage_post_zero_categories_returns_html_400_preserving_edits(client):
    c, _ = client
    sub_id = db.insert_subscriber("reader@example.com", ["cs.DC"], ["oldkw"], 5)
    token = tokens.make_manage_token(sub_id)

    r = c.post(
        f"/manage?token={token}",
        data={"keywords": "transformer, diffusion", "max_papers": "12"},
        headers={"Accept": "application/json"},
    )

    assert r.status_code == 400
    assert "text/html" in r.headers["content-type"]
    assert 'id="manage-banner"' in r.text
    assert "Keep at least one arXiv category selected" in r.text
    assert "transformer, diffusion" in r.text
    assert 'name="max_papers" value="12"' in r.text


def test_manage_post_over_20_categories_returns_html_400_preserving_edits(client):
    c, _ = client
    sub_id = db.insert_subscriber("reader@example.com", ["cs.DC"], [], 5)
    token = tokens.make_manage_token(sub_id)

    r = c.post(
        f"/manage?token={token}",
        data={
            "categories": TWENTY_ONE_CATS,
            "keywords": "agents, reasoning",
            "max_papers": "17",
        },
        headers={"Accept": "application/json"},
    )

    assert r.status_code == 400
    assert "text/html" in r.headers["content-type"]
    assert "Choose up to 20 categories (you have 21 selected)." in r.text
    assert "agents, reasoning" in r.text
    assert 'name="max_papers" value="17"' in r.text
    assert re.search(r'value="cs\.LG"\s+checked', r.text)


# === POST /subscribe content-negotiation ===


def test_subscribe_html_valid_redirects_303_for_allowed_and_suppressed(client):
    c, sent = client
    email = "htmluser@example.com"

    r_allowed = c.post(
        "/subscribe",
        data={"email": email, "categories": ["cs.DC"], "max_papers": 4},
        headers={"Accept": "text/html,application/xhtml+xml"},
        follow_redirects=False,
    )
    assert r_allowed.status_code == 303
    assert r_allowed.headers["location"] == "/subscribe/sent"
    assert len(sent) == 1

    # Suppress recipient and submit again — response must be identical 303.
    db.suppress_confirmations(tokens.email_hmac(email))
    r_suppressed = c.post(
        "/subscribe",
        data={"email": email, "categories": ["cs.DC"], "max_papers": 4},
        headers={"Accept": "text/html"},
        follow_redirects=False,
    )
    assert r_suppressed.status_code == 303
    assert r_suppressed.headers["location"] == "/subscribe/sent"
    assert len(sent) == 1  # No new email sent

    r_sent = c.get("/subscribe/sent")
    assert r_sent.status_code == 200
    assert "Check your" in r_sent.text

    r_robots = c.get("/robots.txt")
    assert r_robots.status_code == 200
    assert "Disallow: /subscribe/sent" in r_robots.text


def test_subscribe_html_invalid_inputs_rerender_form_preserving_values(client):
    c, _ = client

    # 0 categories -> 400 HTML form.html with preserved email, keywords, max_papers
    r_no_cats = c.post(
        "/subscribe",
        data={
            "email": "kept@example.com",
            "keywords": "graph, attention",
            "max_papers": "9",
        },
        headers={"Accept": "text/html"},
    )
    assert r_no_cats.status_code == 400
    assert "text/html" in r_no_cats.headers["content-type"]
    assert 'value="kept@example.com"' in r_no_cats.text
    assert "graph, attention" in r_no_cats.text
    assert 'name="max_papers" value="9"' in r_no_cats.text
    assert "Pick at least one arXiv category" in r_no_cats.text

    # Invalid email -> 400 HTML form.html with preserved email, categories, keywords
    r_bad_email = c.post(
        "/subscribe",
        data={
            "email": "not-an-email",
            "categories": ["cs.LG"],
            "keywords": "scaling",
            "max_papers": "6",
        },
        headers={"Accept": "text/html"},
    )
    assert r_bad_email.status_code == 400
    assert "text/html" in r_bad_email.headers["content-type"]
    assert 'value="not-an-email"' in r_bad_email.text
    assert "scaling" in r_bad_email.text
    assert re.search(r'value="cs\.LG"\s+checked', r_bad_email.text)


def test_subscribe_html_rate_limit_429_renders_form_html(client, monkeypatch):
    c, _ = client
    monkeypatch.setattr(main, "SUBSCRIBE_RATE_PER_DAY", 1)
    main.limiter.reset()
    try:
        r1 = c.post(
            "/subscribe",
            data={"email": "one@example.com", "categories": ["cs.DC"], "max_papers": 4},
            headers={"Accept": "text/html"},
            follow_redirects=False,
        )
        assert r1.status_code == 303

        r2 = c.post(
            "/subscribe",
            data={"email": "two@example.com", "categories": ["cs.DC"], "max_papers": 4},
            headers={"Accept": "text/html"},
        )
        assert r2.status_code == 429
        assert "text/html" in r2.headers["content-type"]
        assert "Too many attempts from this address" in r2.text
    finally:
        main.limiter.reset()


@pytest.mark.parametrize("accept", [None, "application/json"])
def test_subscribe_json_valid_and_error_codes(client, monkeypatch, accept):
    c, _ = client
    headers = {"Accept": accept} if accept else {}

    ok = c.post(
        "/subscribe",
        data={"email": "JsonUser@Example.com", "categories": ["cs.DC"], "max_papers": 5},
        headers=headers,
    )
    assert ok.status_code == 202
    assert ok.json() == {"status": "pending_confirmation", "email": "jsonuser@example.com"}

    bad_email = c.post(
        "/subscribe",
        data={"email": "invalid", "categories": ["cs.DC"]},
        headers=headers,
    )
    assert bad_email.status_code == 400
    assert bad_email.json()["error"] == "invalid_email"

    no_cats = c.post(
        "/subscribe",
        data={"email": "a@example.com"},
        headers=headers,
    )
    assert no_cats.status_code == 400
    assert no_cats.json()["error"] == "no_categories"

    too_many = c.post(
        "/subscribe",
        data={"email": "a@example.com", "categories": TWENTY_ONE_CATS},
        headers=headers,
    )
    assert too_many.status_code == 400
    assert too_many.json()["error"] == "too_many_categories"

    monkeypatch.setattr(main, "DISPOSABLE_BLOCKLIST", {"throwaway.test"})
    disposable = c.post(
        "/subscribe",
        data={"email": "a@throwaway.test", "categories": ["cs.DC"]},
        headers=headers,
    )
    assert disposable.status_code == 400
    assert disposable.json()["error"] == "disposable_domain"
