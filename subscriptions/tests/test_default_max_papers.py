"""Tests for #50: default max_papers = 8 for new signups without migrating existing subscribers."""

import db
import lifecycle
import main
import pytest
import tokens
from fastapi.testclient import TestClient


@pytest.fixture
def client(monkeypatch):
    sent: list[dict] = []

    def fake_send(to_addr, token, categories):
        sent.append({"to": to_addr, "token": token, "cats": categories})

    monkeypatch.setattr(main.email_outbound, "send_confirmation", fake_send)
    return TestClient(main.app), sent


def test_form_page_defaults_max_papers_to_8(client):
    c, _ = client
    r = c.get("/")
    assert r.status_code == 200
    assert 'id="cap-inline-input" type="number" min="1" max="30" value="8"' in r.text
    assert 'id="max_papers" type="number" name="max_papers" value="8" min="1" max="30"' in r.text


def test_subscribe_without_max_papers_stores_and_confirms_8(client):
    c, sent = client
    r = c.post(
        "/subscribe",
        data={"email": "newreader@example.com", "categories": ["cs.DC"]},
    )
    assert r.status_code == 202
    assert len(sent) == 1

    confirm_r = c.get(f"/confirm?token={sent[0]['token']}")
    assert confirm_r.status_code == 200
    assert "<strong>8 papers</strong>" in confirm_r.text

    sub = db.find_by_email("newreader@example.com")
    assert sub is not None
    assert sub.max_papers == 8
    assert lifecycle.DEFAULT_MAX_PAPERS == 8


@pytest.mark.parametrize("legacy_cap", [4, 15])
def test_existing_subscriber_preserves_cap_across_init_and_manage(client, legacy_cap):
    c, _ = client
    email = f"legacy{legacy_cap}@example.com"
    sub_id = db.insert_subscriber(email, ["cs.DC"], ["agents"], legacy_cap)

    # Re-running init_db() must not alter existing rows.
    db.init_db()
    sub_after_init = db.get_subscriber_by_id(sub_id)
    assert sub_after_init is not None
    assert sub_after_init.max_papers == legacy_cap

    token = tokens.make_manage_token(sub_id)
    get_r = c.get(f"/manage?token={token}")
    assert get_r.status_code == 200
    assert f'name="max_papers" value="{legacy_cap}"' in get_r.text

    # POST /manage omitting max_papers must preserve the subscriber's existing cap.
    post_r = c.post(
        f"/manage?token={token}",
        data={"categories": ["cs.DC", "cs.AI"], "keywords": "agents, llm"},
        follow_redirects=False,
    )
    assert post_r.status_code == 303

    sub_after_post = db.get_subscriber_by_id(sub_id)
    assert sub_after_post is not None
    assert sub_after_post.max_papers == legacy_cap
    assert sub_after_post.categories == ["cs.DC", "cs.AI"]


def test_pending_confirmation_with_legacy_max_papers_4_confirms_with_4(client):
    c, _ = client
    email = "pending4@example.com"
    token = tokens.make_confirm_token(email)
    db.store_pending(
        tokens.hash_token(token),
        email,
        {"categories": ["cs.LG"], "keywords": ["rag"], "max_papers": 4},
    )

    confirm_r = c.get(f"/confirm?token={token}")
    assert confirm_r.status_code == 200
    assert "<strong>4 papers</strong>" in confirm_r.text

    sub = db.find_by_email(email)
    assert sub is not None
    assert sub.max_papers == 4
