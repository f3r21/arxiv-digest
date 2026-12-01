"""Validacion del payload del formulario (sin red, sin SMTP)."""

import main
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(monkeypatch):
    """Mock el envio SMTP para que /subscribe no necesite MailHog/Resend."""
    sent: list[dict] = []

    def fake_send(to_addr, token, categories):
        sent.append({"to": to_addr, "token": token, "cats": categories})

    monkeypatch.setattr(main.email_outbound, "send_confirmation", fake_send)
    main.sent_log = sent
    return TestClient(main.app), sent


def test_subscribe_happy_path(client):
    c, sent = client
    r = c.post(
        "/subscribe",
        data={
            "email": "alice@example.com",
            "categories": ["cs.DC", "cs.AI"],
            "keywords": "kubernetes, serverless",
            "max_papers": 10,
        },
    )
    assert r.status_code == 202, r.text
    assert r.json()["email"] == "alice@example.com"
    assert len(sent) == 1
    assert sent[0]["to"] == "alice@example.com"
    assert sent[0]["cats"] == ["cs.DC", "cs.AI"]


def test_subscribe_rejects_no_categories(client):
    c, _ = client
    r = c.post("/subscribe", data={"email": "x@example.com", "max_papers": 10})
    assert r.status_code == 400
    assert "categoria" in r.json()["detail"].lower()


def test_subscribe_rejects_only_invalid_categories(client):
    c, _ = client
    r = c.post(
        "/subscribe",
        data={
            "email": "x@example.com",
            "categories": ["bogus.XX", "nope.YY"],
            "max_papers": 10,
        },
    )
    assert r.status_code == 400


def test_subscribe_rejects_too_many_categories(client):
    """21 categorias validas debe pegar nuestro check de 400."""
    c, _ = client
    r = c.post(
        "/subscribe",
        data={
            "email": "many-cats@example.com",
            "categories": [
                "cs.AI", "cs.DC", "cs.LG", "cs.CL", "cs.CR", "cs.CV",
                "cs.DB", "cs.DS", "cs.GT", "cs.HC", "cs.IT", "cs.LO",
                "cs.NE", "cs.NI", "cs.OS", "cs.PL", "cs.RO", "cs.SC",
                "cs.SE", "cs.SI", "cs.SY",
            ],
            "max_papers": "10",
        },
    )
    assert r.status_code == 400, r.text
    assert "20 categorias" in r.json()["detail"]


def test_subscribe_clamps_max_papers(client):
    c, sent = client
    r = c.post(
        "/subscribe",
        data={"email": "y@example.com", "categories": "cs.DC", "max_papers": 999},
    )
    assert r.status_code == 202
    assert len(sent) == 1
    confirm = c.get(f"/confirm?token={sent[0]['token']}")
    assert confirm.status_code == 200
    sub = main.db.find_by_email("y@example.com")
    assert sub is not None
    assert sub.max_papers == 30


def test_subscribe_invalid_email_400(client):
    c, _ = client
    r = c.post(
        "/subscribe",
        data={"email": "not-an-email", "categories": "cs.DC", "max_papers": 10},
    )
    assert r.status_code == 400
    assert "email" in r.json()["detail"].lower()


def test_health(client):
    c, _ = client
    r = c.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_categories_json(client):
    c, _ = client
    r = c.get("/categories.json")
    assert r.status_code == 200
    cats = r.json()
    assert len(cats) > 150
    codes = {e["code"] for e in cats}
    assert {"cs.DC", "cs.AI", "stat.ML"} <= codes
