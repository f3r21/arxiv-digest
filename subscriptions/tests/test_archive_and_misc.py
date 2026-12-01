"""Tests for archive HTML/XML/sitemap endpoints, /preview, /admin/subscribers, and seed_from_env."""

import json
import xml.etree.ElementTree as ET

import archive_repo
import db
import main
from fastapi.testclient import TestClient


def _write_edition(
    archive_dir,
    category: str,
    date_str: str,
    title: str = "Paper <A & B> ]]>",
    issue: int = 7,
):
    cat_dir = archive_dir / category
    cat_dir.mkdir(parents=True, exist_ok=True)
    (cat_dir / f"{date_str}.json").write_text(
        json.dumps(
            {
                "category": category,
                "date": date_str,
                "issue": issue,
                "generated_at": f"{date_str}T07:00:00+00:00",
                "papers": [
                    {
                        "arxiv_id": "2611.00001",
                        "title": title,
                        "authors": ["Alice"],
                        "abstract": "Abstract.",
                        "categories": [category],
                        "published": f"{date_str}T00:00:00Z",
                        "pdf_url": "https://arxiv.org/pdf/2611.00001",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )


def test_archive_routes_and_valid_xml_feeds(tmp_path, monkeypatch):
    monkeypatch.setattr(archive_repo, "ARCHIVE_DIR", tmp_path)
    _write_edition(tmp_path, "cs.AI", "2026-11-30")
    client = TestClient(main.app)

    assert client.get("/archive").status_code == 200
    assert "cs.AI" in client.get("/archive").text

    cat_resp = client.get("/archive/cs.AI")
    assert cat_resp.status_code == 200
    assert "2026-11-30" in cat_resp.text

    ed_resp = client.get("/archive/cs.AI/2026-11-30")
    assert ed_resp.status_code == 200
    assert "2611.00001" in ed_resp.text

    assert client.get("/archive/bogus.XX").status_code == 404
    assert client.get("/archive/cs.AI/2026-01-01").status_code == 404

    feed_resp = client.get("/archive/cs.AI/feed.xml")
    assert feed_resp.status_code == 200
    root = ET.fromstring(feed_resp.text)  # noqa: S314  # test-generated XML
    ns = "{http://www.w3.org/2005/Atom}"
    author = root.find(f"{ns}author/{ns}name")
    assert author is not None and author.text == "The Daily Abstract"
    summary = root.find(f"{ns}entry/{ns}summary")
    assert summary is not None and "]]>" not in (summary.text or "")

    sitemap_resp = client.get("/sitemap.xml")
    assert sitemap_resp.status_code == 200
    sroot = ET.fromstring(sitemap_resp.text)  # noqa: S314  # test-generated XML
    locs = {
        el.text
        for el in sroot.findall("{http://www.sitemaps.org/schemas/sitemap/0.9}url/{http://www.sitemaps.org/schemas/sitemap/0.9}loc")
    }
    assert any(loc.endswith("/archive/cs.AI/2026-11-30") for loc in locs)


def test_preview_fallback_and_real_snapshot(tmp_path, monkeypatch):
    preview_path = tmp_path / "public_digest_preview.json"
    monkeypatch.setattr(main, "PUBLIC_PREVIEW_PATH", preview_path)
    monkeypatch.setattr(main, "_preview_cache", None)
    monkeypatch.setattr(main, "_preview_cache_at", 0.0)
    client = TestClient(main.app)

    mock_resp = client.get("/preview")
    assert mock_resp.status_code == 200

    preview_path.write_text(
        json.dumps(
            {
                "issue": 99,
                "sent_at": "2026-11-30T07:00:00Z",
                "is_mock": False,
                "papers": [
                    {
                        "arxiv_id": "2611.99999",
                        "title": "Live Preview Paper",
                        "authors": ["Bob"],
                        "abstract": "Live abstract.",
                        "match_reason": "cs.AI",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(main, "_preview_cache", None)
    monkeypatch.setattr(main, "_preview_cache_at", 0.0)
    real_resp = client.get("/preview")
    assert real_resp.status_code == 200
    assert "Live Preview Paper" in real_resp.text


def test_admin_subscribers_gate(monkeypatch):
    db.insert_subscriber("admin-test@example.com", ["cs.AI"], ["llm"], 8)
    client = TestClient(main.app)

    monkeypatch.setenv("EXPOSE_ADMIN", "0")
    assert client.get("/admin/subscribers").status_code == 404

    monkeypatch.setenv("EXPOSE_ADMIN", "1")
    r = client.get("/admin/subscribers")
    assert r.status_code == 200
    data = r.json()
    assert len(data) == 1
    assert data[0]["email"] == "admin-test@example.com"


def test_seed_from_env_skips_local_and_seeds_valid_once(monkeypatch):
    monkeypatch.setenv("RECIPIENT", "seed@local")
    main.seed_from_env()
    assert db.list_active() == []

    monkeypatch.setenv("RECIPIENT", "seed@example.com")
    monkeypatch.setenv("SEED_SUBSCRIBER_CATEGORIES", "cs.AI,cs.LG")
    monkeypatch.setenv("SEED_SUBSCRIBER_KEYWORDS", "rag, agents")
    monkeypatch.setenv("SEED_SUBSCRIBER_MAX_PAPERS", "6")
    main.seed_from_env()
    main.seed_from_env()  # idempotent

    subs = db.list_active()
    assert len(subs) == 1
    assert subs[0].email == "seed@example.com"
    assert subs[0].categories == ["cs.AI", "cs.LG"]
    assert subs[0].max_papers == 6
