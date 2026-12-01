"""Deep module for handling inbound reply messages.

Encapsulates idempotency checks, daily cap enforcement, body parsing,
snapshot mapping, SMTP delivery, and failure classification behind clean
Protocols so tests can exercise every branch without monkeypatching.
"""

import logging
import smtplib
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any, Protocol

from inbox import InboxBackend
from pdf_downloader import (
    AttachmentBudget,
    PdfDownloadResult,
    classify_license,
    safe_pdf_filename,
)
from reply_parser import parse_issue_number, parse_reply
from subscriber_repo import DigestSnapshot, Subscriber

logger = logging.getLogger("listener")


class ReplyOutcome(StrEnum):
    """Result of handling a single inbound message."""

    REPLIED = "replied"
    UNKNOWN_SENDER = "unknown_sender"
    CAP_REACHED = "cap_reached"
    NO_NUMBERS = "no_numbers"
    NO_SNAPSHOT = "no_snapshot"
    STALE_ISSUE = "stale_issue"
    OUT_OF_RANGE = "out_of_range"
    SMTP_FAILED = "smtp_failed"
    TRANSIENT_ERROR = "transient_error"
    TERMINAL_ERROR = "terminal_error"
    ALREADY_PROCESSED = "already_processed"


@dataclass(frozen=True)
class ReplyCaps:
    """Daily reply limits per subscriber and across all subscribers."""

    per_sub: int = 5
    global_daily: int = 10


class SubscriberLookup(Protocol):
    def find_by_email(self, email: str) -> Subscriber | None: ...
    def get_last_digest_snapshot(self, subscriber_id: int) -> DigestSnapshot | None: ...


class RepliesStore(Protocol):
    def is_processed(self, msg_id: str) -> bool: ...
    def mark_processed(self, msg_id: str) -> None: ...
    def record_reply_sent(
        self, msg_id: str, subscriber_id: int, when: datetime
    ) -> None: ...
    def count_replies_sent(
        self, day: str, subscriber_id: int | None = None
    ) -> int: ...


class PdfFetcher(Protocol):
    def fetch(self, arxiv_id: str, budget: AttachmentBudget) -> PdfDownloadResult: ...


class ReplySender(Protocol):
    def send(
        self,
        *,
        to_addr: str,
        original_subject: str,
        papers: list[dict[str, Any]],
        manage_url: str | None,
        unsubscribe_url: str | None,
        attachments: list[tuple[str, bytes]] | None = None,
    ) -> None: ...


class LinksBuilder(Protocol):
    def manage_url(self, subscriber_id: int) -> str: ...
    def unsubscribe_url(self, subscriber_id: int) -> str: ...


def select_papers(
    numbers: list[int], snapshot: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Map reply numbers to snapshot papers, skipping numbers out of range."""
    out: list[dict[str, Any]] = []
    for n in numbers:
        if not (1 <= n <= len(snapshot)):
            logger.info("PROFILE: number %d out of range (1-%d)", n, len(snapshot))
            continue
        p = snapshot[n - 1]
        out.append({
            "number": n,
            "title": p.get("title", ""),
            "arxiv_id": p.get("arxiv_id", ""),
            "authors": list(p.get("authors") or []),
            "license": str(p.get("license") or ""),
        })
    return out


def _describe_smtp_error(exc: BaseException) -> str:
    """Error class and SMTP code only: SMTP error texts can quote the recipient address."""
    code = getattr(exc, "smtp_code", None)
    return f"{type(exc).__name__} {code}" if code else type(exc).__name__


class ReplyHandler:
    """Processes inbound reply messages and classifies outcomes."""

    def __init__(
        self,
        *,
        inbox: InboxBackend,
        subscribers: SubscriberLookup,
        replies: RepliesStore,
        sender: ReplySender,
        links: LinksBuilder,
        caps: ReplyCaps,
        transient_errors: tuple[type[BaseException], ...],
        pdf_fetcher: PdfFetcher | None = None,
    ) -> None:
        self._inbox = inbox
        self._subscribers = subscribers
        self._replies = replies
        self._sender = sender
        self._links = links
        self._caps = caps
        self._transient_errors = transient_errors
        self._pdf_fetcher = pdf_fetcher

    def _prepare_deliveries(
        self, papers: list[dict[str, Any]]
    ) -> list[tuple[str, bytes]]:
        """Classify licenses and fetch attachable PDFs within the per-email budget."""
        budget = AttachmentBudget()
        attachments: list[tuple[str, bytes]] = []
        for paper in papers:
            lic = classify_license(paper.get("license"))
            paper["license_label"] = lic.label
            paper["license_uri"] = lic.canonical_uri
            if not lic.attachable:
                paper["delivery"] = "link"
                paper["attachment_filename"] = None
                paper["link_reason"] = "license"
                continue
            if self._pdf_fetcher is None:
                paper["delivery"] = "link"
                paper["attachment_filename"] = None
                paper["link_reason"] = "unavailable"
                continue
            try:
                res = self._pdf_fetcher.fetch(paper["arxiv_id"], budget)
            except Exception as exc:
                logger.warning(
                    "WARN: unexpected pdf fetch error for %s: %s",
                    paper["arxiv_id"],
                    type(exc).__name__,
                )
                res = PdfDownloadResult(
                    ok=False,
                    filename=safe_pdf_filename(paper["arxiv_id"]),
                    reason="network_error",
                )
            if res.ok and res.data is not None:
                paper["delivery"] = "attached"
                paper["attachment_filename"] = res.filename
                paper["link_reason"] = None
                attachments.append((res.filename, res.data))
            else:
                paper["delivery"] = "link"
                paper["attachment_filename"] = None
                paper["link_reason"] = res.reason or "network_error"
        return attachments

    def _finish(self, msg_id: str) -> None:
        self._replies.mark_processed(msg_id)
        self._inbox.delete_message(msg_id)

    def _finish_best_effort(self, msg_id: str) -> None:
        try:
            self._replies.mark_processed(msg_id)
        except Exception as exc:
            logger.error("ERROR: could not mark msg %s processed: %s", msg_id, exc)
        try:
            self._inbox.delete_message(msg_id)
        except Exception as exc:
            logger.error("ERROR: could not delete msg %s: %s", msg_id, exc)

    def _cap_reached(self, subscriber_id: int, now: datetime) -> str | None:
        day = now.astimezone(UTC).date().isoformat()
        if self._replies.count_replies_sent(day, None) >= self._caps.global_daily:
            return f"global cap {self._caps.global_daily}/day"
        if self._replies.count_replies_sent(day, subscriber_id) >= self._caps.per_sub:
            return f"per-subscriber cap {self._caps.per_sub}/day"
        return None

    def _reply_to(
        self, sub: Subscriber, msg: dict[str, Any], now: datetime
    ) -> ReplyOutcome:
        msg_id = msg["id"]
        cap = self._cap_reached(sub.id, now)
        if cap:
            logger.warning(
                "WARN: sub=%d hit the %s; no reply for msg %s", sub.id, cap, msg_id
            )
            self._finish(msg_id)
            return ReplyOutcome.CAP_REACHED

        snapshot = self._subscribers.get_last_digest_snapshot(sub.id)
        if snapshot is None or not snapshot.papers:
            logger.warning(
                "WARN: sub=%d has no digest snapshot; dropping msg %s",
                sub.id,
                msg_id,
            )
            self._finish(msg_id)
            return ReplyOutcome.NO_SNAPSHOT

        requested_issue = parse_issue_number(msg.get("subject"))
        if (
            requested_issue is not None
            and snapshot.issue is not None
            and requested_issue != snapshot.issue
        ):
            logger.warning(
                "WARN: sub=%d replied to stale issue No. %d (latest is No. %d); dropping msg %s",
                sub.id,
                requested_issue,
                snapshot.issue,
                msg_id,
            )
            self._finish(msg_id)
            return ReplyOutcome.STALE_ISSUE
        if requested_issue is None:
            logger.info(
                "PROFILE: sub=%d reply missing issue number; "
                "using latest snapshot No. %s for msg %s",
                sub.id,
                snapshot.issue,
                msg_id,
            )

        # Fetched only for known senders under their cap with a matching/current snapshot:
        # each body costs a Mailsac API call.
        numbers = parse_reply(self._inbox.fetch_body(msg_id))
        if not numbers:
            logger.info(
                "PROFILE: sub=%d sent no valid numbers, dropping msg %s", sub.id, msg_id
            )
            self._finish(msg_id)
            return ReplyOutcome.NO_NUMBERS

        logger.info("PROFILE: sub=%d asked for numbers %s", sub.id, numbers)
        papers = select_papers(numbers, snapshot.papers)
        if not papers:
            logger.info(
                "PROFILE: sub=%d asked only for out-of-range numbers, dropping msg %s",
                sub.id,
                msg_id,
            )
            self._finish(msg_id)
            return ReplyOutcome.OUT_OF_RANGE

        attachments = self._prepare_deliveries(papers)
        try:
            self._sender.send(
                to_addr=sub.email,
                original_subject=msg.get("subject", ""),
                papers=papers,
                manage_url=self._links.manage_url(sub.id),
                unsubscribe_url=self._links.unsubscribe_url(sub.id),
                attachments=attachments or None,
            )
        except (smtplib.SMTPException, OSError) as exc:
            # Terminal: retrying every poll could resend or loop forever on a rejection.
            logger.error(
                "ERROR: SMTP send failed for sub=%d msg %s, not retrying: %s",
                sub.id,
                msg_id,
                _describe_smtp_error(exc),
            )
            self._finish(msg_id)
            return ReplyOutcome.SMTP_FAILED
        finally:
            attachments.clear()

        try:
            self._replies.record_reply_sent(msg_id, sub.id, now)
        except Exception as exc:
            logger.error(
                "ERROR: reply sent to sub=%d for msg %s but logging it failed: %s",
                sub.id,
                msg_id,
                exc,
            )
            self._finish_best_effort(msg_id)
            return ReplyOutcome.REPLIED

        logger.info(
            "RESULT: reply sent to sub=%d with %d papers %s",
            sub.id,
            len(papers),
            [p["number"] for p in papers],
        )
        self._inbox.delete_message(msg_id)
        return ReplyOutcome.REPLIED

    def handle_message(self, msg: dict[str, Any], now: datetime) -> ReplyOutcome:
        """Process a single inbox message and return its ReplyOutcome."""
        msg_id = msg["id"]
        if self._replies.is_processed(msg_id):
            return ReplyOutcome.ALREADY_PROCESSED

        try:
            sender = (msg.get("sender") or "").strip().lower()
            sub = self._subscribers.find_by_email(sender) if sender else None
            if not sub:
                logger.info("PROFILE: unknown sender, dropping msg %s", msg_id)
                self._finish(msg_id)
                return ReplyOutcome.UNKNOWN_SENDER
            try:
                return self._reply_to(sub, msg, now)
            except self._transient_errors:
                raise
            except Exception as exc:
                logger.error(
                    "ERROR: msg %s from sub=%d failed, not retrying: %s: %s",
                    msg_id,
                    sub.id,
                    type(exc).__name__,
                    exc,
                )
                self._finish_best_effort(msg_id)
                return ReplyOutcome.TERMINAL_ERROR
        except self._transient_errors as exc:
            logger.error(
                "ERROR: processing msg %s failed, retrying next poll: %s",
                msg_id,
                exc,
            )
            return ReplyOutcome.TRANSIENT_ERROR
        except Exception as exc:
            logger.error(
                "ERROR: processing msg %s failed, not retrying: %s: %s",
                msg_id,
                type(exc).__name__,
                exc,
            )
            self._finish_best_effort(msg_id)
            return ReplyOutcome.TERMINAL_ERROR

    def poll_once(self, now: datetime | None = None) -> list[ReplyOutcome]:
        """Process every unprocessed message in the inbox and return their outcomes."""
        current = now or datetime.now(UTC)
        outcomes: list[ReplyOutcome] = []
        for msg in self._inbox.list_messages():
            outcome = self.handle_message(msg, current)
            if outcome != ReplyOutcome.ALREADY_PROCESSED:
                outcomes.append(outcome)
        return outcomes
