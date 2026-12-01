"""Direct SQLite tests for digest/subscriber_repo.py."""

import json
import sqlite3
from datetime import UTC, datetime, timedelta

import pytest
import subscriber_repo


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    db_path = tmp_path / "subscribers.db"
    monkeypatch.setattr(subscriber_repo, "DATA_DIR", tmp_path)
    monkeypatch.setattr(subscriber_repo, "DB_PATH", db_path)
    with sqlite3.connect(db_path) as c:
        c.executescript(
            """
            CREATE TABLE subscribers (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                email           TEXT NOT NULL UNIQUE COLLATE NOCASE,
                categories_json TEXT NOT NULL,
                keywords_json   TEXT NOT NULL DEFAULT '[]',
                max_papers      INTEGER NOT NULL DEFAULT 8,
                confirmed_at    TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                unsubscribed_at TEXT,
                source          TEXT DEFAULT 'web'
            );
            CREATE TABLE subscriber_seen_papers (
                subscriber_id INTEGER NOT NULL
                    REFERENCES subscribers(id) ON DELETE CASCADE,
                arxiv_id      TEXT NOT NULL,
                seen_at       TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (subscriber_id, arxiv_id)
            );
            CREATE TABLE subscriber_last_digest (
                subscriber_id INTEGER PRIMARY KEY
                    REFERENCES subscribers(id) ON DELETE CASCADE,
                issue         INTEGER NOT NULL,
                sent_at       TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                papers_json   TEXT NOT NULL
            );
            CREATE TABLE digest_issues (
                id                INTEGER PRIMARY KEY AUTOINCREMENT,
                sent_at           TEXT DEFAULT CURRENT_TIMESTAMP,
                subscriber_count  INTEGER NOT NULL,
                total_papers_sent INTEGER NOT NULL
            );
            """
        )
    return db_path


def test_subscriber_repo_crud_and_atomic_delivery(temp_db):
    with sqlite3.connect(temp_db) as c:
        sub_id = int(
            c.execute(
                "INSERT INTO subscribers (email, categories_json, keywords_json, max_papers) "
                "VALUES (?, ?, ?, ?)",
                ("a@example.com", json.dumps(["cs.AI"]), json.dumps(["llm"]), 8),
            ).lastrowid
        )
        c.execute(
            "INSERT INTO subscribers (email, categories_json, unsubscribed_at) "
            "VALUES (?, ?, CURRENT_TIMESTAMP)",
            ("gone@example.com", json.dumps(["cs.AI"])),
        )

    active = subscriber_repo.list_active_subscribers()
    assert len(active) == 1
    assert active[0].id == sub_id
    assert active[0].keywords == ["llm"]

    assert subscriber_repo.get_unseen_for(sub_id, ["p1", "p2"]) == {"p1", "p2"}
    assert subscriber_repo.get_unseen_for(sub_id, []) == set()

    issue = subscriber_repo.next_issue_number()
    assert issue == 1
    assert subscriber_repo.record_delivery(
        sub_id,
        issue,
        [{"arxiv_id": "p1", "title": "Paper 1", "authors": ["A"], "pdf_url": "u"}],
    )
    assert subscriber_repo.get_unseen_for(sub_id, ["p1", "p2"]) == {"p2"}
    subscriber_repo.finalize_issue(issue, 1, 1)

    # Missing/unsubscribed subscriber returns False
    assert subscriber_repo.record_delivery(999, issue, [{"arxiv_id": "p3"}]) is False

    # issue_started_since checks UTC threshold
    assert subscriber_repo.issue_started_since(datetime.now(UTC) - timedelta(minutes=5)) is True
    assert subscriber_repo.issue_started_since(datetime.now(UTC) + timedelta(minutes=5)) is False

    # prune_seen_older_than removes only old rows
    with sqlite3.connect(temp_db) as c:
        c.execute(
            "INSERT INTO subscriber_seen_papers (subscriber_id, arxiv_id, seen_at) "
            "VALUES (?, ?, datetime('now', '-40 days'))",
            (sub_id, "old-p"),
        )
    assert subscriber_repo.prune_seen_older_than(30) == 1
    assert subscriber_repo.get_unseen_for(sub_id, ["p1", "old-p"]) == {"old-p"}
