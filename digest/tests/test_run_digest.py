"""End-to-end tests for main.run_digest.

Fakes sit at the external boundaries only: the arXiv fetch, the SMTP
server, the healthchecks.io HTTP ping and the translator (disabled via
an empty TRANSLATOR_URL). The SQLite DB is a real temp file.
"""

import json
import sqlite3
import urllib.request
from datetime import UTC, datetime, timedelta, timezone

import email_sender
import main
import pytest
import subscriber_repo
from arxiv_client import ArxivFetchError, FetchResult


def arxiv_timestamp(days_ago: float) -> str:
    """`published` in the format the arXiv Atom feed uses."""
    t = datetime.now(UTC) - timedelta(days=days_ago)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


PAPERS = [
    {
        "arxiv_id": "2611.00001",
        "title": "Distributed Consensus at Scale",
        "abstract": "We study consensus.",
        "authors": ["A. Author"],
        "categories": ["cs.DC"],
        "published": arxiv_timestamp(1),
        "pdf_url": "https://arxiv.org/pdf/2611.00001",
    },
    {
        "arxiv_id": "2611.00002",
        "title": "Scheduling Pods",
        "abstract": "We schedule pods.",
        "authors": ["B. Author"],
        "categories": ["cs.DC"],
        "published": arxiv_timestamp(1),
        "pdf_url": "https://arxiv.org/pdf/2611.00002",
    },
]


class FakeSMTP:
    """Stands in for smtplib.SMTP. Records sent messages; fails for chosen recipients."""

    sent: list = []
    failing_recipients: set = set()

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
        if msg["To"] in FakeSMTP.failing_recipients:
            # Real SMTP errors (e.g. SMTPRecipientsRefused) quote the address.
            raise OSError(f"550 recipient refused: {msg['To']}")
        FakeSMTP.sent.append(msg)


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Temp DB with a subscribers table plus fakes for every external service."""
    monkeypatch.setattr(subscriber_repo, "DATA_DIR", tmp_path)
    monkeypatch.setattr(subscriber_repo, "DB_PATH", tmp_path / "subscribers.db")
    monkeypatch.setattr(main, "ARCHIVE_DIR", tmp_path / "archive")
    monkeypatch.setattr(main, "PUBLIC_PREVIEW_PATH", tmp_path / "preview.json")
    monkeypatch.delenv("TRANSLATOR_URL", raising=False)

    with sqlite3.connect(tmp_path / "subscribers.db") as c:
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

    FakeSMTP.sent = []
    FakeSMTP.failing_recipients = set()
    monkeypatch.setattr(email_sender.smtplib, "SMTP", FakeSMTP)

    fetched = {"papers": list(PAPERS)}
    monkeypatch.setattr(
        main, "fetch_papers", lambda cats, max_results=0: list(fetched["papers"])
    )

    pings: list[tuple[str, bytes | None]] = []

    def fake_urlopen(req, timeout=None):
        if isinstance(req, urllib.request.Request):
            pings.append((req.full_url, req.data))
        else:
            pings.append((req, None))

    monkeypatch.setattr(main, "HEALTHCHECK_URL", "https://hc.example/ping/abc")
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    return {"tmp": tmp_path, "pings": pings, "fetched": fetched}


def add_subscriber(env, email, categories=("cs.DC",)) -> int:
    with sqlite3.connect(env["tmp"] / "subscribers.db") as c:
        cur = c.execute(
            "INSERT INTO subscribers (email, categories_json) VALUES (?, ?)",
            (email, json.dumps(list(categories))),
        )
        return int(cur.lastrowid)


def snapshot_for(env, subscriber_id):
    """Read the reply snapshot the way the listener does (cross-service contract)."""
    with sqlite3.connect(env["tmp"] / "subscribers.db") as c:
        row = c.execute(
            "SELECT issue, papers_json FROM subscriber_last_digest "
            "WHERE subscriber_id = ?",
            (subscriber_id,),
        ).fetchone()
    if row is None:
        return None
    return row[0], [p["arxiv_id"] for p in json.loads(row[1])]


def seen_ids(subscriber_id):
    ids = [p["arxiv_id"] for p in PAPERS]
    return set(ids) - subscriber_repo.get_unseen_for(subscriber_id, ids)


def test_successful_send_writes_snapshot_and_seen(env):
    sub_id = add_subscriber(env, "ok@example.com")

    main.run_digest()

    assert [m["To"] for m in FakeSMTP.sent] == ["ok@example.com"]
    issue, ids = snapshot_for(env, sub_id)
    assert ids == ["2611.00001", "2611.00002"]
    assert seen_ids(sub_id) == {"2611.00001", "2611.00002"}


def test_smtp_failure_writes_neither_snapshot_nor_seen(env):
    ok_id = add_subscriber(env, "ok@example.com")
    bad_id = add_subscriber(env, "bad@example.com")
    FakeSMTP.failing_recipients = {"bad@example.com"}

    main.run_digest()

    assert snapshot_for(env, bad_id) is None
    assert seen_ids(bad_id) == set()
    # The healthy subscriber is unaffected by the other one's failure.
    assert snapshot_for(env, ok_id) is not None
    assert seen_ids(ok_id) == {"2611.00001", "2611.00002"}


def test_failed_seen_write_rolls_back_the_snapshot(env):
    # The email goes out, then the second write of the delivery record
    # fails. Snapshot and seen marks share one transaction, so the
    # snapshot upsert must be rolled back with it.
    sub_id = add_subscriber(env, "ok@example.com")
    with sqlite3.connect(env["tmp"] / "subscribers.db") as c:
        c.execute(
            "CREATE TRIGGER fail_seen BEFORE INSERT ON subscriber_seen_papers "
            "BEGIN SELECT RAISE(ABORT, 'injected seen failure'); END"
        )

    main.run_digest()

    assert [m["To"] for m in FakeSMTP.sent] == ["ok@example.com"]
    assert snapshot_for(env, sub_id) is None
    assert seen_ids(sub_id) == set()


def test_any_failed_send_pings_fail_with_counts(env):
    add_subscriber(env, "ok@example.com")
    add_subscriber(env, "bad@example.com")
    FakeSMTP.failing_recipients = {"bad@example.com"}

    main.run_digest()

    urls = [u for u, _ in env["pings"]]
    assert urls == [
        "https://hc.example/ping/abc/start",
        "https://hc.example/ping/abc/fail",
    ]
    body = env["pings"][-1][1].decode()
    assert "sent=1" in body
    assert "failed=1" in body


def test_all_sends_ok_pings_ok(env):
    add_subscriber(env, "ok@example.com")

    main.run_digest()

    urls = [u for u, _ in env["pings"]]
    assert urls == [
        "https://hc.example/ping/abc/start",
        "https://hc.example/ping/abc",
    ]


def test_list_unsubscribe_is_https_one_click_without_mailto(env):
    add_subscriber(env, "ok@example.com")

    main.run_digest()

    msg = FakeSMTP.sent[0]
    header = msg["List-Unsubscribe"]
    assert "mailto:" not in header
    assert header.startswith("<https://localhost/unsubscribe?token=")
    assert header.endswith(">")
    assert header.count("<") == 1
    assert msg["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"


def test_logs_identify_subscribers_by_id_not_email(env, caplog):
    ok_id = add_subscriber(env, "ok@example.com")
    bad_id = add_subscriber(env, "bad@example.com")
    add_subscriber(env, "math@example.com", categories=("math.AG",))
    FakeSMTP.failing_recipients = {"bad@example.com"}

    with caplog.at_level("INFO", logger="digest"):
        main.run_digest()

    text = caplog.text
    assert "@example.com" not in text
    assert f"id={ok_id}" in text
    assert f"id={bad_id}" in text


def test_run_prunes_seen_marks_older_than_30_days(env):
    sub_id = add_subscriber(env, "ok@example.com", categories=("math.AG",))
    with sqlite3.connect(env["tmp"] / "subscribers.db") as c:
        c.executemany(
            "INSERT INTO subscriber_seen_papers (subscriber_id, arxiv_id, seen_at) "
            "VALUES (?, ?, datetime('now', ?))",
            [
                (sub_id, "2611.00001", "-31 days"),
                (sub_id, "2611.00002", "-29 days"),
            ],
        )

    main.run_digest()

    assert seen_ids(sub_id) == {"2611.00002"}


def test_papers_older_than_seen_retention_are_never_sent(env):
    # A low-traffic category can return months-old papers in the fetch
    # window; once their seen mark is pruned they must not be re-sent.
    sub_id = add_subscriber(env, "ok@example.com")
    old = dict(PAPERS[0], published=arxiv_timestamp(31))
    env["fetched"]["papers"] = [old, PAPERS[1]]

    main.run_digest()

    _, ids = snapshot_for(env, sub_id)
    assert ids == ["2611.00002"]


def test_catch_up_runs_once_when_started_after_the_hour(env, monkeypatch):
    add_subscriber(env, "ok@example.com")
    monkeypatch.setattr(main, "DIGEST_HOUR", "00:00")

    assert main.catch_up_if_missed() is True
    assert len(FakeSMTP.sent) == 1

    # A second restart the same day finds today's issue and does nothing.
    assert main.catch_up_if_missed() is False
    assert len(FakeSMTP.sent) == 1


def test_catch_up_runs_when_only_yesterdays_issue_exists(env, monkeypatch):
    add_subscriber(env, "ok@example.com")
    monkeypatch.setattr(main, "DIGEST_HOUR", "00:00")
    with sqlite3.connect(env["tmp"] / "subscribers.db") as c:
        c.execute(
            "INSERT INTO digest_issues (sent_at, subscriber_count, total_papers_sent) "
            "VALUES (datetime('now', '-1 day'), 1, 2)"
        )

    assert main.catch_up_if_missed() is True
    assert len(FakeSMTP.sent) == 1


def test_catch_up_does_nothing_before_the_hour(env, monkeypatch):
    add_subscriber(env, "ok@example.com")
    monkeypatch.setattr(main, "DIGEST_HOUR", "07:00")
    lima = timezone(timedelta(hours=-5))
    six_am = datetime(2026, 11, 17, 6, 0, tzinfo=lima)

    assert main.catch_up_if_missed(now=six_am) is False
    assert FakeSMTP.sent == []


def test_empty_arxiv_no_announcement_pings_ok_and_sends_nothing(env):
    add_subscriber(env, "ok@example.com")
    env["fetched"]["papers"] = []

    report = main.run_digest()

    assert report.status == "no_announcement"
    assert FakeSMTP.sent == []
    urls = [u for u, _ in env["pings"]]
    assert urls == [
        "https://hc.example/ping/abc/start",
        "https://hc.example/ping/abc",
    ]
    assert b"status=no_announcement" in env["pings"][-1][1]


def test_arxiv_fetch_error_pings_fail_and_sends_nothing(env, monkeypatch):
    add_subscriber(env, "ok@example.com")

    def boom(cats, max_results=0):
        raise ArxivFetchError("HTTP 503")

    monkeypatch.setattr(main, "fetch_papers", boom)
    report = main.run_digest()

    assert report.status == "fetch_error"
    assert FakeSMTP.sent == []
    urls = [u for u, _ in env["pings"]]
    assert urls == [
        "https://hc.example/ping/abc/start",
        "https://hc.example/ping/abc/fail",
    ]


def test_archive_indexed_by_announce_date(env, monkeypatch):
    add_subscriber(env, "ok@example.com")
    monkeypatch.setattr(
        main,
        "fetch_papers",
        lambda cats, max_results=0: FetchResult(
            papers=list(PAPERS), announce_date="2026-11-28"
        ),
    )

    main.run_digest()

    assert (env["tmp"] / "archive" / "cs.DC" / "2026-11-28.json").is_file()


def test_deferred_retry_scheduled_once_on_first_fetch_error(env, monkeypatch):
    add_subscriber(env, "ok@example.com")
    main.schedule.clear()
    try:
        monkeypatch.setattr(
            main,
            "fetch_papers",
            lambda cats, max_results=0: (_ for _ in ()).throw(ArxivFetchError("503")),
        )
        report = main.run_digest(allow_deferred_retry=True)

        assert report.status == "fetch_error"
        # First failure schedules deferred retry and does NOT ping /fail yet.
        assert [u for u, _ in env["pings"]] == ["https://hc.example/ping/abc/start"]
        retry_jobs = main.schedule.get_jobs(main.RETRY_JOB_TAG)
        assert len(retry_jobs) == 1

        # Retry recovers -> sends digest, pings /ok, and cancels job.
        monkeypatch.setattr(
            main, "fetch_papers", lambda cats, max_results=0: list(PAPERS)
        )
        res = retry_jobs[0].job_func()
        assert res is main.schedule.CancelJob
        assert len(FakeSMTP.sent) == 1
        assert env["pings"][-1][0] == "https://hc.example/ping/abc"
    finally:
        main.schedule.clear()


def test_deferred_retry_second_failure_pings_fail(env, monkeypatch):
    add_subscriber(env, "ok@example.com")
    main.schedule.clear()
    try:
        monkeypatch.setattr(
            main,
            "fetch_papers",
            lambda cats, max_results=0: (_ for _ in ()).throw(ArxivFetchError("503")),
        )
        main.run_digest(allow_deferred_retry=True)
        retry_jobs = main.schedule.get_jobs(main.RETRY_JOB_TAG)
        assert len(retry_jobs) == 1

        res = retry_jobs[0].job_func()
        assert res is main.schedule.CancelJob
        assert env["pings"][-1][0] == "https://hc.example/ping/abc/fail"
    finally:
        main.schedule.clear()


class _StopLoop(Exception):
    pass


def test_startup_with_run_now_skips_catch_up(env, monkeypatch):
    # RUN_NOW already ran today's digest at startup. Even when it found no
    # papers (so no issue row exists), catch-up must not query arXiv again.
    add_subscriber(env, "ok@example.com")
    env["fetched"]["papers"] = []
    fetches = []
    monkeypatch.setattr(
        main,
        "fetch_papers",
        lambda cats, max_results=0: fetches.append(cats) or [],
    )
    monkeypatch.setattr(main, "DIGEST_HOUR", "00:00")
    monkeypatch.setattr(main, "ALIVE_FILE", env["tmp"] / "alive")
    monkeypatch.setenv("RUN_NOW", "1")

    def stop(_seconds):
        raise _StopLoop

    monkeypatch.setattr(main.time, "sleep", stop)
    try:
        with pytest.raises(_StopLoop):
            main.main()
    finally:
        main.schedule.clear()

    assert len(fetches) == 1
    assert (env["tmp"] / "alive").exists()


@pytest.mark.parametrize("with_foreign_keys", [False, True], ids=["fk-less", "fk-cascade"])
def test_mid_run_purge_leaves_zero_orphans_and_pings_ok(
    tmp_path, monkeypatch, with_foreign_keys
):
    """Purging a subscriber between list_active_subscribers() and record_delivery()
    must not fail the run or leave orphan rows, with or without FK CASCADE."""
    db_path = tmp_path / "subscribers.db"
    monkeypatch.setattr(subscriber_repo, "DATA_DIR", tmp_path)
    monkeypatch.setattr(subscriber_repo, "DB_PATH", db_path)
    monkeypatch.setattr(main, "ARCHIVE_DIR", tmp_path / "archive")
    monkeypatch.setattr(main, "PUBLIC_PREVIEW_PATH", tmp_path / "preview.json")
    monkeypatch.delenv("TRANSLATOR_URL", raising=False)

    fk_clause = " REFERENCES subscribers(id) ON DELETE CASCADE" if with_foreign_keys else ""
    with sqlite3.connect(db_path) as c:
        c.executescript(
            f"""
            CREATE TABLE subscribers (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                email TEXT NOT NULL UNIQUE,
                categories_json TEXT NOT NULL,
                keywords_json TEXT NOT NULL DEFAULT '[]',
                max_papers INTEGER NOT NULL DEFAULT 10,
                unsubscribed_at TEXT
            );
            CREATE TABLE subscriber_seen_papers (
                subscriber_id INTEGER NOT NULL{fk_clause},
                arxiv_id TEXT NOT NULL,
                seen_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (subscriber_id, arxiv_id)
            );
            CREATE TABLE subscriber_last_digest (
                subscriber_id INTEGER PRIMARY KEY{fk_clause},
                issue INTEGER NOT NULL,
                sent_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                papers_json TEXT NOT NULL
            );
            CREATE TABLE digest_issues (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                sent_at TEXT DEFAULT CURRENT_TIMESTAMP,
                subscriber_count INTEGER NOT NULL,
                total_papers_sent INTEGER NOT NULL
            );
            """
        )
        purged_id = int(
            c.execute(
                "INSERT INTO subscribers (email, categories_json) VALUES (?, ?)",
                ("purged@example.com", '["cs.DC"]'),
            ).lastrowid
        )
        kept_id = int(
            c.execute(
                "INSERT INTO subscribers (email, categories_json) VALUES (?, ?)",
                ("kept@example.com", '["cs.DC"]'),
            ).lastrowid
        )

    FakeSMTP.sent = []
    FakeSMTP.failing_recipients = set()
    monkeypatch.setattr(email_sender.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(main, "fetch_papers", lambda cats, max_results=0: list(PAPERS))

    pings: list[tuple[str, bytes | None]] = []

    def fake_urlopen(req, timeout=None):
        pings.append((req.full_url, req.data))

    monkeypatch.setattr(main, "HEALTHCHECK_URL", "https://hc.example/ping/abc")
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    real_send = main.send_digest_to

    def send_then_purge(sub, picked, issue, **kwargs):
        real_send(sub, picked, issue, **kwargs)
        if sub.id == purged_id:
            # Mirror subscriptions/db.py purge_subscriber() landing before record_delivery().
            with sqlite3.connect(db_path) as c:
                c.execute("DELETE FROM subscriber_seen_papers WHERE subscriber_id = ?", (sub.id,))
                c.execute("DELETE FROM subscriber_last_digest WHERE subscriber_id = ?", (sub.id,))
                c.execute("DELETE FROM subscribers WHERE id = ?", (sub.id,))

    monkeypatch.setattr(main, "send_digest_to", send_then_purge)

    main.run_digest()

    assert [u for u, _ in pings] == [
        "https://hc.example/ping/abc/start",
        "https://hc.example/ping/abc",
    ]
    assert "/fail" not in pings[-1][0]
    body = pings[-1][1].decode()
    assert "failed=0" in body

    with sqlite3.connect(db_path) as c:
        orphan_last = c.execute(
            "SELECT COUNT(*) FROM subscriber_last_digest WHERE subscriber_id = ?",
            (purged_id,),
        ).fetchone()[0]
        orphan_seen = c.execute(
            "SELECT COUNT(*) FROM subscriber_seen_papers WHERE subscriber_id = ?",
            (purged_id,),
        ).fetchone()[0]
        kept_last = c.execute(
            "SELECT COUNT(*) FROM subscriber_last_digest WHERE subscriber_id = ?",
            (kept_id,),
        ).fetchone()[0]
        kept_seen = c.execute(
            "SELECT COUNT(*) FROM subscriber_seen_papers WHERE subscriber_id = ?",
            (kept_id,),
        ).fetchone()[0]

    assert orphan_last == 0
    assert orphan_seen == 0
    assert kept_last == 1
    assert kept_seen == len(PAPERS)


def test_run_digest_propagates_omitted_into_email(env):
    with sqlite3.connect(env["tmp"] / "subscribers.db") as c:
        c.execute(
            "INSERT INTO subscribers (email, categories_json, max_papers) VALUES (?, ?, ?)",
            ("capped@example.com", '["cs.DC"]', 1),
        )

    main.run_digest()

    assert len(FakeSMTP.sent) == 1
    msg = FakeSMTP.sent[0]
    text_body = msg.get_body(preferencelist=("plain",)).get_content()
    html_body = msg.get_body(preferencelist=("html",)).get_content()
    assert "(+ 1 papers omitidos.)" in text_body
    assert "+ 1 papers omitidos." in html_body
