"""Cross-service JSON contract tests for digest outputs (reply snapshot & archive)."""

import json
import sqlite3

import subscriber_repo
from archive_writer import ARCHIVE_PAPER_FIELDS, ArchiveWriter


def test_record_delivery_writes_listener_snapshot_contract(tmp_path, monkeypatch):
    db_path = tmp_path / "subscribers.db"
    monkeypatch.setattr(subscriber_repo, "DATA_DIR", tmp_path)
    monkeypatch.setattr(subscriber_repo, "DB_PATH", db_path)
    with sqlite3.connect(db_path) as c:
        c.executescript(
            """
            CREATE TABLE subscribers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL UNIQUE,
                categories_json TEXT NOT NULL,
                keywords_json TEXT NOT NULL DEFAULT '[]',
                max_papers INTEGER NOT NULL DEFAULT 8,
                unsubscribed_at TEXT
            );
            CREATE TABLE subscriber_seen_papers (
                subscriber_id INTEGER NOT NULL,
                arxiv_id TEXT NOT NULL,
                seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (subscriber_id, arxiv_id)
            );
            CREATE TABLE subscriber_last_digest (
                subscriber_id INTEGER PRIMARY KEY,
                issue INTEGER NOT NULL,
                sent_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                papers_json TEXT NOT NULL
            );
            """
        )
        sub_id = int(
            c.execute(
                "INSERT INTO subscribers (email, categories_json) VALUES (?, ?)",
                ("reader@example.com", '["cs.AI"]'),
            ).lastrowid
        )

    papers = [
        {
            "arxiv_id": "2611.00001",
            "title": "Contract Paper",
            "authors": ["A. Author"],
            "pdf_url": "https://arxiv.org/pdf/2611.00001",
            "license": "http://creativecommons.org/licenses/by/4.0/",
        },
        {
            "arxiv_id": "2611.00002",
            "title": "Legacy Paper Without License",
            "authors": ["B. Author"],
            "pdf_url": "https://arxiv.org/pdf/2611.00002",
        },
    ]
    assert subscriber_repo.record_delivery(sub_id, 12, papers) is True
    assert "license" not in papers[1]

    with sqlite3.connect(db_path) as c:
        row = c.execute(
            "SELECT issue, papers_json FROM subscriber_last_digest WHERE subscriber_id = ?",
            (sub_id,),
        ).fetchone()
    assert row[0] == 12
    loaded = json.loads(row[1])
    assert isinstance(loaded, list) and len(loaded) == 2
    assert {"arxiv_id", "title", "authors", "pdf_url", "license"} <= set(loaded[0].keys())
    assert loaded[0]["license"] == "http://creativecommons.org/licenses/by/4.0/"
    assert loaded[1]["license"] == ""


def test_archive_writer_emits_subscriptions_archive_contract(tmp_path):
    writer = ArchiveWriter(tmp_path / "archive", tmp_path / "preview.json")
    writer.write_edition(
        [
            {
                "arxiv_id": "2611.00001",
                "title": "Contract Paper",
                "authors": ["A. Author"],
                "abstract": "Abstract text.",
                "categories": ["cs.AI"],
                "published": "2026-11-30T00:00:00Z",
                "pdf_url": "https://arxiv.org/pdf/2611.00001",
                "license": "http://creativecommons.org/licenses/by/4.0/",
            }
        ],
        issue=12,
        date_str="2026-11-30",
    )
    payload = json.loads(
        (tmp_path / "archive" / "cs.AI" / "2026-11-30.json").read_text(encoding="utf-8")
    )
    assert {"category", "date", "issue", "generated_at", "papers"} <= set(payload.keys())
    assert set(ARCHIVE_PAPER_FIELDS) <= set(payload["papers"][0].keys())
    assert payload["papers"][0]["license"] == "http://creativecommons.org/licenses/by/4.0/"
