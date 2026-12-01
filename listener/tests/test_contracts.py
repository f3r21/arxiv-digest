"""Cross-service JSON contract test for subscriber_last_digest.papers_json."""

import json
import sqlite3

import subscriber_repo
from reply_handler import select_papers


def test_listener_reads_digest_papers_json_contract(tmp_path, monkeypatch):
    db_path = tmp_path / "subscribers.db"
    monkeypatch.setattr(subscriber_repo, "DATA_DIR", tmp_path)
    monkeypatch.setattr(subscriber_repo, "DB_PATH", db_path)

    # Exact schema & payload written by digest/subscriber_repo.py
    payload = [
        {
            "arxiv_id": "2611.00001",
            "title": "Contract Paper",
            "authors": ["A. Author"],
            "pdf_url": "https://arxiv.org/pdf/2611.00001",
            "license": "http://creativecommons.org/licenses/by/4.0/",
        },
        {
            "arxiv_id": "2611.00002",
            "title": "Legacy Snapshot Paper",
            "authors": ["B. Author"],
            "pdf_url": "https://arxiv.org/pdf/2611.00002",
        },
    ]
    with sqlite3.connect(db_path) as c:
        c.executescript(
            """
            CREATE TABLE subscriber_last_digest (
                subscriber_id INTEGER PRIMARY KEY,
                issue INTEGER NOT NULL,
                sent_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                papers_json TEXT NOT NULL
            );
            """
        )
        c.execute(
            "INSERT INTO subscriber_last_digest (subscriber_id, issue, papers_json) "
            "VALUES (1, 12, ?)",
            (json.dumps(payload),),
        )

    snap = subscriber_repo.get_last_digest_snapshot(1)
    assert snap is not None
    assert snap.issue == 12
    snapshot = subscriber_repo.get_last_digest_for(1)
    assert snapshot == snap.papers
    selected = select_papers([1, 2], snapshot)
    assert selected == [
        {
            "number": 1,
            "title": "Contract Paper",
            "arxiv_id": "2611.00001",
            "authors": ["A. Author"],
            "license": "http://creativecommons.org/licenses/by/4.0/",
        },
        {
            "number": 2,
            "title": "Legacy Snapshot Paper",
            "arxiv_id": "2611.00002",
            "authors": ["B. Author"],
            "license": "",
        },
    ]
