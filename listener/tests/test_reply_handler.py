"""Direct tests for reply_handler.ReplyHandler without monkeypatching."""

import logging
import smtplib
import sqlite3
from datetime import UTC, datetime
from typing import Any

import pytest
import requests
from pdf_downloader import AttachmentBudget, PdfDownloadResult
from reply_handler import ReplyCaps, ReplyHandler, ReplyOutcome
from subscriber_repo import DigestSnapshot, Subscriber


class _InMemoryInbox:
    def __init__(self) -> None:
        self.messages: list[dict[str, Any]] = []
        self.bodies: dict[str, str] = {}
        self.deleted: list[str] = []
        self.body_calls: list[str] = []

    def add(self, msg_id: str, sender: str, body: str, subject: str = "No. 1") -> None:
        self.messages.append({"id": msg_id, "sender": sender, "subject": subject})
        self.bodies[msg_id] = body

    def verify_private(self) -> None:
        pass

    def list_messages(self) -> list[dict[str, Any]]:
        return list(self.messages)

    def fetch_body(self, msg_id: str) -> str:
        self.body_calls.append(msg_id)
        return self.bodies[msg_id]

    def delete_message(self, msg_id: str) -> None:
        self.deleted.append(msg_id)


class _FakeSubscribers:
    def __init__(
        self,
        subs: dict[str, Subscriber],
        snapshots: dict[int, DigestSnapshot | list[dict]],
    ) -> None:
        self._subs = subs
        self._snapshots = snapshots
        self.raise_on_lookup: BaseException | None = None
        self.raise_on_snapshot: BaseException | None = None

    def find_by_email(self, email: str) -> Subscriber | None:
        if self.raise_on_lookup is not None:
            raise self.raise_on_lookup
        return self._subs.get(email)

    def get_last_digest_snapshot(self, subscriber_id: int) -> DigestSnapshot | None:
        if self.raise_on_snapshot is not None:
            raise self.raise_on_snapshot
        snap = self._snapshots.get(subscriber_id)
        if snap is None:
            return None
        if isinstance(snap, DigestSnapshot):
            return snap
        return DigestSnapshot(issue=1, papers=list(snap))


class _InMemoryReplies:
    def __init__(self) -> None:
        self.processed: set[str] = set()
        self.sent: list[tuple[str, int, str]] = []

    def is_processed(self, msg_id: str) -> bool:
        return msg_id in self.processed

    def mark_processed(self, msg_id: str) -> None:
        self.processed.add(msg_id)

    def record_reply_sent(self, msg_id: str, subscriber_id: int, when: datetime) -> None:
        self.sent.append((msg_id, subscriber_id, when.astimezone(UTC).date().isoformat()))
        self.processed.add(msg_id)

    def count_replies_sent(self, day: str, subscriber_id: int | None = None) -> int:
        return sum(
            1
            for _, sid, d in self.sent
            if d == day and (subscriber_id is None or sid == subscriber_id)
        )


class _InMemorySender:
    def __init__(self, fail_with: BaseException | None = None) -> None:
        self.outbox: list[dict[str, Any]] = []
        self.fail_with = fail_with

    def send(self, **kwargs: Any) -> None:
        if self.fail_with is not None:
            raise self.fail_with
        self.outbox.append(kwargs)


class _FakeLinks:
    def manage_url(self, subscriber_id: int) -> str:
        return f"https://example.test/manage?id={subscriber_id}"

    def unsubscribe_url(self, subscriber_id: int) -> str:
        return f"https://example.test/unsub?id={subscriber_id}"


def _make_handler(
    *,
    inbox: _InMemoryInbox,
    subscribers: _FakeSubscribers,
    replies: _InMemoryReplies | None = None,
    sender: _InMemorySender | None = None,
    caps: ReplyCaps | None = None,
    pdf_fetcher: Any = None,
) -> ReplyHandler:
    return ReplyHandler(
        inbox=inbox,
        subscribers=subscribers,
        replies=replies or _InMemoryReplies(),
        sender=sender or _InMemorySender(),
        links=_FakeLinks(),
        caps=caps or ReplyCaps(per_sub=2, global_daily=5),
        transient_errors=(sqlite3.OperationalError, requests.RequestException),
        pdf_fetcher=pdf_fetcher,
    )


def test_all_reply_outcomes():
    now = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
    sub = Subscriber(id=1, email="ana@example.com")
    sub_no_snap = Subscriber(id=2, email="nosnap@example.com")
    snapshot = [{"arxiv_id": "2611.00001", "title": "Paper One"}]
    subs = _FakeSubscribers(
        {"ana@example.com": sub, "nosnap@example.com": sub_no_snap},
        {1: snapshot},
    )

    inbox = _InMemoryInbox()
    inbox.add("m-unknown", "stranger@example.com", "1")
    inbox.add("m-nonum", "ana@example.com", "thanks!")
    inbox.add("m-nosnap", "nosnap@example.com", "1")
    inbox.add("m-oor", "ana@example.com", "9")
    inbox.add("m-ok", "ana@example.com", "1")

    replies = _InMemoryReplies()
    sender = _InMemorySender()
    handler = _make_handler(inbox=inbox, subscribers=subs, replies=replies, sender=sender)

    outcomes = handler.poll_once(now=now)
    assert outcomes == [
        ReplyOutcome.UNKNOWN_SENDER,
        ReplyOutcome.NO_NUMBERS,
        ReplyOutcome.NO_SNAPSHOT,
        ReplyOutcome.OUT_OF_RANGE,
        ReplyOutcome.REPLIED,
    ]
    # Body was NOT fetched for unknown sender or missing snapshot
    assert "m-unknown" not in inbox.body_calls
    assert "m-nosnap" not in inbox.body_calls
    assert len(sender.outbox) == 1
    assert handler.handle_message({"id": "m-ok", "sender": "ana@example.com"}, now) == (
        ReplyOutcome.ALREADY_PROCESSED
    )


def test_cap_reached_smtp_failed_transient_and_terminal_outcomes():
    now = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
    sub = Subscriber(id=1, email="ana@example.com")
    subs = _FakeSubscribers({"ana@example.com": sub}, {1: [{"arxiv_id": "1", "title": "T"}]})
    replies = _InMemoryReplies()
    replies.record_reply_sent("prev", 1, now)

    inbox = _InMemoryInbox()
    inbox.add("m-cap", "ana@example.com", "1")
    handler_cap = _make_handler(
        inbox=inbox,
        subscribers=subs,
        replies=replies,
        caps=ReplyCaps(per_sub=1, global_daily=5),
    )
    assert handler_cap.poll_once(now=now) == [ReplyOutcome.CAP_REACHED]
    assert inbox.body_calls == []

    inbox2 = _InMemoryInbox()
    inbox2.add("m-smtp", "ana@example.com", "1")
    handler_smtp = _make_handler(
        inbox=inbox2,
        subscribers=subs,
        sender=_InMemorySender(fail_with=smtplib.SMTPDataError(554, b"rejected")),
    )
    assert handler_smtp.poll_once(now=now) == [ReplyOutcome.SMTP_FAILED]

    subs.raise_on_lookup = sqlite3.OperationalError("database is locked")
    inbox3 = _InMemoryInbox()
    inbox3.add("m-lock", "ana@example.com", "1")
    replies3 = _InMemoryReplies()
    handler_lock = _make_handler(inbox=inbox3, subscribers=subs, replies=replies3)
    assert handler_lock.poll_once(now=now) == [ReplyOutcome.TRANSIENT_ERROR]
    assert not replies3.is_processed("m-lock")

    subs.raise_on_lookup = RuntimeError("unexpected bug")
    inbox4 = _InMemoryInbox()
    inbox4.add("m-err", "ana@example.com", "1")
    replies4 = _InMemoryReplies()
    handler_err = _make_handler(inbox=inbox4, subscribers=subs, replies=replies4)
    assert handler_err.poll_once(now=now) == [ReplyOutcome.TERMINAL_ERROR]
    assert replies4.is_processed("m-err")


def test_reply_handler_attaches_cc_papers_and_degrades_failures():
    class _FakeFetcher:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def fetch(self, arxiv_id: str, budget: AttachmentBudget) -> PdfDownloadResult:
            self.calls.append(arxiv_id)
            if arxiv_id == "2611.00001":
                data = b"%PDF-1.5\nok"
                budget.consume(len(data))
                return PdfDownloadResult(ok=True, filename="2611.00001.pdf", data=data)
            raise RuntimeError("boom")

    now = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
    sub = Subscriber(id=1, email="ana@example.com")
    snapshot = [
        {
            "arxiv_id": "2611.00001",
            "title": "CC Paper",
            "authors": ["Ada"],
            "license": "http://creativecommons.org/licenses/by/4.0/",
        },
        {
            "arxiv_id": "2611.00002",
            "title": "Non-CC Paper",
            "authors": ["Bob"],
            "license": "http://arxiv.org/licenses/nonexclusive-distrib/1.0/",
        },
        {
            "arxiv_id": "2611.00003",
            "title": "Broken Fetch Paper",
            "authors": ["Cid"],
            "license": "http://creativecommons.org/publicdomain/zero/1.0/",
        },
    ]
    subs = _FakeSubscribers({"ana@example.com": sub}, {1: snapshot})
    inbox = _InMemoryInbox()
    inbox.add("m-mix", "ana@example.com", "1 2 3")
    sender = _InMemorySender()
    fetcher = _FakeFetcher()

    # Capture attachments passed at send time since ReplyHandler clears the list afterwards.
    captured_attachments: list[Any] = []
    orig_send = sender.send

    def _recording_send(**kwargs: Any) -> None:
        captured_attachments.append(list(kwargs.get("attachments") or []))
        orig_send(**kwargs)

    sender.send = _recording_send  # type: ignore[method-assign]

    handler = _make_handler(inbox=inbox, subscribers=subs, sender=sender, pdf_fetcher=fetcher)
    assert handler.poll_once(now=now) == [ReplyOutcome.REPLIED]
    assert fetcher.calls == ["2611.00001", "2611.00003"]
    assert captured_attachments == [[("2611.00001.pdf", b"%PDF-1.5\nok")]]

    sent_papers = sender.outbox[0]["papers"]
    assert sent_papers[0]["delivery"] == "attached"
    assert sent_papers[0]["license_uri"] == "https://creativecommons.org/licenses/by/4.0/"
    assert sent_papers[1]["delivery"] == "link"
    assert sent_papers[1]["link_reason"] == "license"
    assert sent_papers[2]["delivery"] == "link"
    assert sent_papers[2]["link_reason"] == "network_error"


@pytest.mark.parametrize(
    "subject, expected_outcome",
    [
        ("Re: The Daily Abstract No. 42 - cs.LG", ReplyOutcome.REPLIED),
        ("Re: The Daily Abstract No. 042 - cs.LG", ReplyOutcome.REPLIED),
        ("Re: The Daily Abstract No. 41 - cs.LG", ReplyOutcome.STALE_ISSUE),
        ("Re: The Daily Abstract No. 999 - cs.LG", ReplyOutcome.STALE_ISSUE),
        ("=?utf-8?q?Re:_The_Daily_Abstract_No._41_-_cs.LG?=", ReplyOutcome.STALE_ISSUE),
        ("Re: The Daily Abstract No. 0 - cs.LG", ReplyOutcome.REPLIED),
        ("Thanks for the papers", ReplyOutcome.REPLIED),
        ("", ReplyOutcome.REPLIED),
        (None, ReplyOutcome.REPLIED),
    ],
)
def test_issue_number_validation(subject, expected_outcome, caplog):
    now = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
    sub = Subscriber(id=1, email="ana@example.com")
    snap = DigestSnapshot(issue=42, papers=[{"arxiv_id": "2611.00001", "title": "Paper One"}])
    subs = _FakeSubscribers({"ana@example.com": sub}, {1: snap})
    inbox = _InMemoryInbox()
    inbox.messages.append({"id": "m-issue", "sender": "ana@example.com", "subject": subject})
    inbox.bodies["m-issue"] = "1"
    replies = _InMemoryReplies()
    sender = _InMemorySender()
    handler = _make_handler(inbox=inbox, subscribers=subs, replies=replies, sender=sender)

    with caplog.at_level(logging.WARNING, logger="listener"):
        outcomes = handler.poll_once(now=now)

    assert outcomes == [expected_outcome]
    assert replies.is_processed("m-issue")
    assert inbox.deleted == ["m-issue"]
    if expected_outcome == ReplyOutcome.STALE_ISSUE:
        assert inbox.body_calls == []
        assert sender.outbox == []
        assert replies.sent == []
        assert "WARN:" in caplog.text
        assert "ana@example.com" not in caplog.text
        if subject:
            assert subject not in caplog.text
    else:
        assert inbox.body_calls == ["m-issue"]
        assert len(sender.outbox) == 1
        assert len(replies.sent) == 1


def test_snapshot_locked_returns_transient_error():
    now = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
    sub = Subscriber(id=1, email="ana@example.com")
    subs = _FakeSubscribers({"ana@example.com": sub}, {1: DigestSnapshot(issue=42, papers=[])})
    subs.raise_on_snapshot = sqlite3.OperationalError("database is locked")
    inbox = _InMemoryInbox()
    inbox.add("m-lock", "ana@example.com", "1", subject="No. 42")
    replies = _InMemoryReplies()
    handler = _make_handler(inbox=inbox, subscribers=subs, replies=replies)

    assert handler.poll_once(now=now) == [ReplyOutcome.TRANSIENT_ERROR]
    assert not replies.is_processed("m-lock")
    assert inbox.body_calls == []
