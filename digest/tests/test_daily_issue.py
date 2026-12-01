"""End-to-end tests for daily_issue.run_daily_issue with in-memory adapters."""

import json
import smtplib
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from archive_writer import ArchiveWriter
from daily_issue import (
    IssueReport,
    SelectionResult,
    is_smtp_quota_error,
    run_daily_issue,
    select_papers_with_omitted,
)
from email_sender import SubscriberView
from subscriber_repo import Subscriber


def _arxiv_ts(days_ago: float) -> str:
    return (datetime.now(UTC) - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


class _SqliteStore:
    """Real SQLite store bound to a temp file without touching module globals."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        with sqlite3.connect(self._db_path) as c:
            c.executescript(
                """
                CREATE TABLE subscribers (
                    id              INTEGER PRIMARY KEY AUTOINCREMENT,
                    email           TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    categories_json TEXT NOT NULL,
                    keywords_json   TEXT NOT NULL DEFAULT '[]',
                    max_papers      INTEGER NOT NULL DEFAULT 15,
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

    def add_subscriber(
        self,
        email: str,
        categories: list[str],
        keywords: list[str] | None = None,
        max_papers: int = 8,
    ) -> int:
        with sqlite3.connect(self._db_path) as c:
            cur = c.execute(
                "INSERT INTO subscribers (email, categories_json, keywords_json, max_papers) "
                "VALUES (?, ?, ?, ?)",
                (email, json.dumps(categories), json.dumps(keywords or []), max_papers),
            )
            return int(cur.lastrowid)

    def list_active_subscribers(self) -> list[Subscriber]:
        with sqlite3.connect(self._db_path) as c:
            c.row_factory = sqlite3.Row
            rows = c.execute(
                "SELECT id, email, categories_json, keywords_json, max_papers "
                "FROM subscribers WHERE unsubscribed_at IS NULL ORDER BY id"
            ).fetchall()
        return [
            Subscriber(
                id=int(r["id"]),
                email=str(r["email"]),
                categories=list(json.loads(r["categories_json"])),
                keywords=list(json.loads(r["keywords_json"])),
                max_papers=int(r["max_papers"]),
            )
            for r in rows
        ]

    def get_unseen_for(self, subscriber_id: int, arxiv_ids: list[str]) -> set[str]:
        if not arxiv_ids:
            return set()
        placeholders = ",".join("?" for _ in arxiv_ids)
        with sqlite3.connect(self._db_path) as c:
            rows = c.execute(
                f"SELECT arxiv_id FROM subscriber_seen_papers "  # noqa: S608
                f"WHERE subscriber_id = ? AND arxiv_id IN ({placeholders})",
                (subscriber_id, *arxiv_ids),
            ).fetchall()
        seen = {r[0] for r in rows}
        return {aid for aid in arxiv_ids if aid not in seen}

    def next_issue_number(self) -> int:
        with sqlite3.connect(self._db_path) as c:
            cur = c.execute(
                "INSERT INTO digest_issues (subscriber_count, total_papers_sent) VALUES (0, 0)"
            )
            return int(cur.lastrowid)

    def record_delivery(
        self, subscriber_id: int, issue: int, papers: list[dict[str, Any]]
    ) -> bool:
        with sqlite3.connect(self._db_path) as c:
            c.execute("BEGIN IMMEDIATE")
            if not c.execute(
                "SELECT 1 FROM subscribers WHERE id = ? AND unsubscribed_at IS NULL",
                (subscriber_id,),
            ).fetchone():
                return False
            c.execute(
                "INSERT INTO subscriber_last_digest (subscriber_id, issue, papers_json) "
                "VALUES (?, ?, ?) "
                "ON CONFLICT(subscriber_id) DO UPDATE SET "
                "issue=excluded.issue, papers_json=excluded.papers_json, sent_at=CURRENT_TIMESTAMP",
                (subscriber_id, issue, json.dumps(papers, ensure_ascii=False)),
            )
            c.executemany(
                "INSERT OR IGNORE INTO subscriber_seen_papers "
                "(subscriber_id, arxiv_id) VALUES (?, ?)",
                [(subscriber_id, p["arxiv_id"]) for p in papers],
            )
            return True

    def finalize_issue(self, issue: int, subscriber_count: int, total_papers_sent: int) -> None:
        with sqlite3.connect(self._db_path) as c:
            c.execute(
                "UPDATE digest_issues SET subscriber_count = ?, total_papers_sent = ? WHERE id = ?",
                (subscriber_count, total_papers_sent, issue),
            )

    def prune_seen_older_than(self, days: int) -> int:
        with sqlite3.connect(self._db_path) as c:
            return int(
                c.execute(
                    "DELETE FROM subscriber_seen_papers WHERE seen_at < datetime('now', ?)",
                    (f"-{days} days",),
                ).rowcount
            )


class _FakeArxiv:
    def __init__(self, papers: list[dict[str, Any]]) -> None:
        self.papers = papers
        self.calls: list[list[str]] = []

    def fetch(self, categories: list[str], max_results: int) -> list[dict[str, Any]]:
        self.calls.append(list(categories))
        return list(self.papers)


class _InMemorySender:
    def __init__(self, failing_emails: set[str] | None = None) -> None:
        self.sent: list[tuple[SubscriberView, list[dict[str, Any]], int]] = []
        self.omitted_counts: list[int] = []
        self.failing = failing_emails or set()

    def send(
        self,
        subscriber: SubscriberView,
        papers: list[dict[str, Any]],
        issue: int,
        *,
        omitted: int = 0,
    ) -> None:
        if subscriber.email in self.failing:
            raise OSError(f"550 refused {subscriber.email}")
        self.sent.append((subscriber, papers, issue))
        self.omitted_counts.append(omitted)


class _FakeTranslator:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def translate_papers(self, papers: list[dict[str, Any]]) -> list[dict[str, Any]]:
        self.calls.append([p["arxiv_id"] for p in papers])
        return [
            {**p, "title": f"[ES] {p['title']}", "abstract": f"[ES] {p['abstract']}"}
            for p in papers
        ]


class _FakeHealthcheck:
    def __init__(self) -> None:
        self.pings: list[tuple[str, str | None]] = []

    def ping(self, status: str, body: str | None = None) -> None:
        self.pings.append((status, body))


@pytest.fixture
def sample_papers() -> list[dict[str, Any]]:
    return [
        {
            "arxiv_id": "2611.00001",
            "title": "Consensus Systems",
            "authors": ["Alice"],
            "abstract": "We study Paxos.",
            "categories": ["cs.DC"],
            "published": _arxiv_ts(1),
            "pdf_url": "https://arxiv.org/pdf/2611.00001",
        },
        {
            "arxiv_id": "2611.00002",
            "title": "Neural Scaling",
            "authors": ["Bob"],
            "abstract": "We study scaling.",
            "categories": ["cs.AI"],
            "published": _arxiv_ts(1),
            "pdf_url": "https://arxiv.org/pdf/2611.00002",
        },
    ]


def test_run_daily_issue_translates_deduplicated_union_once(tmp_path, sample_papers):
    store = _SqliteStore(tmp_path / "subscribers.db")
    store.add_subscriber("one@example.com", ["cs.DC", "cs.AI"])
    store.add_subscriber("two@example.com", ["cs.DC"])

    arxiv = _FakeArxiv(sample_papers)
    sender = _InMemorySender()
    translator = _FakeTranslator()
    hc = _FakeHealthcheck()
    archive = ArchiveWriter(tmp_path / "archive", tmp_path / "preview.json")

    report = run_daily_issue(
        store=store,
        arxiv=arxiv,
        sender=sender,
        archive=archive,
        healthcheck=hc,
        translator=translator,
    )

    assert report == IssueReport(
        issue=1,
        status="ok",
        sent_count=2,
        failed_count=0,
        total_papers_sent=3,
        pruned_seen=0,
    )
    # Two subscribers share 2611.00001, yet translator was called once for 2 unique papers.
    assert translator.calls == [["2611.00001", "2611.00002"]]
    assert len(sender.sent) == 2
    assert sender.sent[0][1][0]["title"] == "[ES] Consensus Systems"
    assert sender.sent[1][1][0]["title"] == "[ES] Consensus Systems"
    assert hc.pings[0] == ("start", None)
    assert hc.pings[1][0] == "ok"
    assert (tmp_path / "preview.json").exists()


def test_run_daily_issue_no_subscribers_pings_ok(tmp_path):
    store = _SqliteStore(tmp_path / "subscribers.db")
    hc = _FakeHealthcheck()
    report = run_daily_issue(
        store=store,
        arxiv=_FakeArxiv([]),
        sender=_InMemorySender(),
        archive=ArchiveWriter(tmp_path / "archive", tmp_path / "preview.json"),
        healthcheck=hc,
    )
    assert report.status == "no_subscribers"
    assert hc.pings == [("start", None), ("ok", None)]


def test_archive_writer_blocks_path_traversal(tmp_path):
    writer = ArchiveWriter(tmp_path / "archive", tmp_path / "preview.json")
    written = writer.write_edition(
        [
            {
                "arxiv_id": "2611.00001",
                "title": "Bad",
                "authors": ["A"],
                "abstract": "B",
                "categories": ["../../etc"],
                "published": _arxiv_ts(1),
                "pdf_url": "https://arxiv.org/pdf/2611.00001",
            },
            {
                "arxiv_id": "2611.00002",
                "title": "Good",
                "authors": ["A"],
                "abstract": "B",
                "categories": ["cs.AI"],
                "published": _arxiv_ts(1),
                "pdf_url": "https://arxiv.org/pdf/2611.00002",
            },
        ],
        issue=7,
        date_str="2026-11-30",
    )
    assert written == 1
    assert (tmp_path / "archive" / "cs.AI" / "2026-11-30.json").is_file()


def test_run_daily_issue_zero_matched_subscribers_still_records_archive(
    tmp_path, sample_papers
):
    store = _SqliteStore(tmp_path / "subscribers.db")
    store.add_subscriber("math@example.com", ["math.AG"])
    hc = _FakeHealthcheck()
    sender = _InMemorySender()

    report = run_daily_issue(
        store=store,
        arxiv=_FakeArxiv(sample_papers),
        sender=sender,
        archive=ArchiveWriter(tmp_path / "archive", tmp_path / "preview.json"),
        healthcheck=hc,
    )

    assert report.status == "ok"
    assert report.issue == 1
    assert report.sent_count == 0
    assert report.total_papers_sent == 0
    assert sender.sent == []
    assert (tmp_path / "archive" / "cs.DC").is_dir()
    assert hc.pings[-1][0] == "ok"


def test_select_papers_with_omitted_ranks_and_counts_omitted():
    sub = Subscriber(
        id=1,
        email="a@example.com",
        categories=["cs.AI"],
        keywords=["rag"],
        max_papers=1,
    )
    candidates = [
        {
            "arxiv_id": "2611.00001",
            "title": "Average Systems",
            "abstract": "RAG helps.",
            "authors": ["A"],
            "categories": ["cs.AI"],
            "published": _arxiv_ts(1),
            "announce_type": "new",
        },
        {
            "arxiv_id": "2611.00002",
            "title": "RAG in Practice",
            "abstract": "Details.",
            "authors": ["B"],
            "categories": ["cs.AI"],
            "published": _arxiv_ts(2),
            "announce_type": "cross",
        },
    ]
    res = select_papers_with_omitted(
        sub, candidates, lambda _sid, ids: set(ids)
    )
    assert isinstance(res, SelectionResult)
    assert [p["arxiv_id"] for p in res.papers] == ["2611.00002"]
    assert res.omitted == 1


def test_run_daily_issue_propagates_omitted_to_sender(tmp_path):
    store = _SqliteStore(tmp_path / "subscribers.db")
    store.add_subscriber("one@example.com", ["cs.DC"], max_papers=1)
    papers = [
        {
            "arxiv_id": "2611.00001",
            "title": "Older",
            "authors": ["A"],
            "abstract": "Abs",
            "categories": ["cs.DC"],
            "published": _arxiv_ts(2),
            "announce_type": "new",
            "pdf_url": "https://arxiv.org/pdf/2611.00001",
        },
        {
            "arxiv_id": "2611.00002",
            "title": "Newer",
            "authors": ["B"],
            "abstract": "Abs",
            "categories": ["cs.DC"],
            "published": _arxiv_ts(1),
            "announce_type": "new",
            "pdf_url": "https://arxiv.org/pdf/2611.00002",
        },
    ]
    sender = _InMemorySender()
    report = run_daily_issue(
        store=store,
        arxiv=_FakeArxiv(papers),
        sender=sender,
        archive=ArchiveWriter(tmp_path / "archive", tmp_path / "preview.json"),
        healthcheck=_FakeHealthcheck(),
    )
    assert report.status == "ok"
    assert sender.omitted_counts == [1]
    assert sender.sent[0][1][0]["arxiv_id"] == "2611.00002"


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (smtplib.SMTPResponseException(429, b"Too many requests"), True),
        (smtplib.SMTPResponseException(450, b"Daily sending quota exceeded"), True),
        (smtplib.SMTPResponseException(451, b"Rate limit exceeded"), True),
        (smtplib.SMTPResponseException(452, b"Too many recipients"), True),
        (smtplib.SMTPResponseException(550, b"Sending limit exceeded"), True),
        (smtplib.SMTPResponseException(550, b"User unknown"), False),
        (
            smtplib.SMTPRecipientsRefused({"a@x.com": (550, b"Recipient refused")}),
            False,
        ),
        (
            smtplib.SMTPRecipientsRefused({"a@x.com": (450, b"ratelimit hit")}),
            True,
        ),
        (OSError("550 quota exceeded"), False),
    ],
)
def test_is_smtp_quota_error(exc, expected):
    assert is_smtp_quota_error(exc) is expected


def test_run_daily_issue_marks_quota_exceeded_without_leaking_email(
    tmp_path, sample_papers, caplog
):
    store = _SqliteStore(tmp_path / "subscribers.db")
    store.add_subscriber("secret-reader@example.com", ["cs.DC"])
    hc = _FakeHealthcheck()

    class _QuotaSender:
        def send(
            self,
            subscriber: SubscriberView,
            papers: list[dict[str, Any]],
            issue: int,
            *,
            omitted: int = 0,
        ) -> None:
            raise smtplib.SMTPResponseException(
                429, f"Rate limit for {subscriber.email}".encode()
            )

    with caplog.at_level("ERROR", logger="digest"):
        report = run_daily_issue(
            store=store,
            arxiv=_FakeArxiv(sample_papers),
            sender=_QuotaSender(),
            archive=ArchiveWriter(tmp_path / "archive", tmp_path / "preview.json"),
            healthcheck=hc,
        )

    assert report.status == "partial_failure"
    assert report.quota_exceeded is True
    assert hc.pings[-1][0] == "fail"
    assert "quota_exceeded=1" in (hc.pings[-1][1] or "")
    assert "SMTP quota/rate limit hit on sub id=1" in caplog.text
    assert "secret-reader@example.com" not in caplog.text


def test_run_daily_issue_aborts_remaining_sends_on_smtp_quota_error(
    tmp_path, sample_papers
):
    store = _SqliteStore(tmp_path / "subscribers.db")
    store.add_subscriber("first@example.com", ["cs.DC"])
    store.add_subscriber("second@example.com", ["cs.DC"])
    store.add_subscriber("third@example.com", ["cs.DC"])
    hc = _FakeHealthcheck()
    attempted: list[str] = []

    class _QuotaOnSecondSender:
        def send(
            self,
            subscriber: SubscriberView,
            papers: list[dict[str, Any]],
            issue: int,
            *,
            omitted: int = 0,
        ) -> None:
            attempted.append(subscriber.email)
            if subscriber.email == "second@example.com":
                raise smtplib.SMTPResponseException(450, b"Daily sending quota exceeded")

    report = run_daily_issue(
        store=store,
        arxiv=_FakeArxiv(sample_papers),
        sender=_QuotaOnSecondSender(),
        archive=ArchiveWriter(tmp_path / "archive", tmp_path / "preview.json"),
        healthcheck=hc,
    )

    assert attempted == ["first@example.com", "second@example.com"]
    assert report.status == "partial_failure"
    assert report.sent_count == 1
    assert report.failed_count == 2
    assert report.quota_exceeded is True
    assert hc.pings[-1][0] == "fail"
    assert "quota_exceeded=1" in (hc.pings[-1][1] or "")


def test_run_daily_issue_attaches_summaries_and_prioritizes_top3_translation(tmp_path):
    store = _SqliteStore(tmp_path / "subscribers.db")
    store.add_subscriber("reader@example.com", ["cs.DC"], keywords=["paxos"], max_papers=6)

    papers = [
        {
            "arxiv_id": f"2611.0000{i}",
            "title": f"Paper {i}",
            "authors": ["Alice"],
            "abstract": f"Intro paper {i} overview. We use paxos here. Tail {i}.",
            "categories": ["cs.DC"],
            "published": _arxiv_ts(1),
            "pdf_url": f"https://arxiv.org/pdf/2611.0000{i}",
        }
        for i in range(1, 6)
    ]

    class _SelectiveTranslator:
        def __init__(self) -> None:
            self.seen_batch: list[dict[str, Any]] = []

        def translate_papers(self, batch: list[dict[str, Any]]) -> list[dict[str, Any]]:
            self.seen_batch = [dict(p) for p in batch]
            out = []
            for p in batch:
                copy = dict(p)
                copy["title"] = f"[ES] {p['title']}"
                if "summary" in p:
                    copy["summary"] = f"[ES] {p['summary']}"
                else:
                    copy["abstract"] = f"[ES] {p['abstract']}"
                out.append(copy)
            return out

    sender = _InMemorySender()
    translator = _SelectiveTranslator()
    report = run_daily_issue(
        store=store,
        arxiv=_FakeArxiv(papers),
        sender=sender,
        archive=ArchiveWriter(tmp_path / "archive", tmp_path / "preview.json"),
        healthcheck=_FakeHealthcheck(),
        translator=translator,
    )

    assert report.status == "ok"
    assert len(translator.seen_batch) == 5
    # First 3 in batch are Top 3 (no summary key); last 2 have summary key.
    assert all("summary" not in p for p in translator.seen_batch[:3])
    assert all("summary" in p for p in translator.seen_batch[3:])

    delivered = sender.sent[0][1]
    assert len(delivered) == 5
    for idx in range(3):
        assert "summary" not in delivered[idx]
        assert delivered[idx]["abstract"].startswith("[ES] ")
    for idx in range(3, 5):
        assert delivered[idx]["summary"].startswith("[ES] We use paxos here.")
        assert delivered[idx]["abstract"].startswith("Intro paper ")


def test_run_daily_issue_attaches_compact_summaries_without_translator(tmp_path):
    store = _SqliteStore(tmp_path / "subscribers.db")
    store.add_subscriber("reader@example.com", ["cs.DC"], max_papers=5)

    papers = [
        {
            "arxiv_id": f"2611.0000{i}",
            "title": f"Paper {i}",
            "authors": ["Alice"],
            "abstract": f"First sentence of paper {i} here. Second sentence.",
            "categories": ["cs.DC"],
            "published": _arxiv_ts(1),
            "pdf_url": f"https://arxiv.org/pdf/2611.0000{i}",
        }
        for i in range(1, 5)
    ]
    sender = _InMemorySender()
    report = run_daily_issue(
        store=store,
        arxiv=_FakeArxiv(papers),
        sender=sender,
        archive=ArchiveWriter(tmp_path / "archive", tmp_path / "preview.json"),
        healthcheck=_FakeHealthcheck(),
        translator=None,
    )
    assert report.status == "ok"
    delivered = sender.sent[0][1]
    assert "summary" not in delivered[0]
    assert "summary" not in delivered[2]
    assert delivered[3]["summary"] == "First sentence of paper 4 here."
