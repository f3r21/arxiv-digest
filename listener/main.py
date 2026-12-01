"""Multi-subscriber reply listener daemon.

Thin wiring entrypoint around reply_handler.ReplyHandler and the poll loop.
"""

import logging
import os
import sqlite3
import sys
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import requests
from db import (
    count_replies_sent,
    init_db,
    is_processed,
    mark_processed,
    record_reply_sent,
)
from email_sender import send_reply
from inbox import InboxBackend, create_backend
from pdf_downloader import PdfDownloader
from reply_handler import ReplyCaps, ReplyHandler, ReplyOutcome
from subscriber_repo import DigestSnapshot, Subscriber, find_by_email, get_last_digest_snapshot
from tokens import build_manage_url, build_unsubscribe_url

logger = logging.getLogger("listener")
# Each message carries its own tag (INIT:, RESULT:, WARN:, ERROR:, PROFILE:).
LOG_FORMAT = "%(asctime)s %(name)s %(message)s"
logging.basicConfig(level=logging.INFO, format=LOG_FORMAT)

POLL_INTERVAL_S = int(os.environ.get("POLL_INTERVAL_S", "30"))
ALIVE_FILE = Path("/tmp/alive")  # noqa: S108  # Docker healthcheck sentinel inside container
REPLY_DAILY_CAP_PER_SUB = int(os.environ.get("REPLY_DAILY_CAP_PER_SUB", "5"))
REPLY_DAILY_CAP_GLOBAL = int(os.environ.get("REPLY_DAILY_CAP_GLOBAL", "10"))
HEALTHCHECK_URL_LISTENER = os.environ.get("HEALTHCHECK_URL_LISTENER", "").strip()

TRANSIENT_ERRORS: tuple[type[BaseException], ...] = (
    sqlite3.OperationalError,
    requests.RequestException,
)


class _SubscriberAdapter:
    def find_by_email(self, email: str) -> Subscriber | None:
        return find_by_email(email)

    def get_last_digest_snapshot(self, subscriber_id: int) -> DigestSnapshot | None:
        return get_last_digest_snapshot(subscriber_id)


class _RepliesAdapter:
    def is_processed(self, msg_id: str) -> bool:
        return is_processed(msg_id)

    def mark_processed(self, msg_id: str) -> None:
        mark_processed(msg_id)

    def record_reply_sent(
        self, msg_id: str, subscriber_id: int, when: datetime
    ) -> None:
        record_reply_sent(msg_id, subscriber_id, when)

    def count_replies_sent(self, day: str, subscriber_id: int | None = None) -> int:
        return count_replies_sent(day, subscriber_id)


class _SenderAdapter:
    def send(
        self,
        *,
        to_addr: str,
        original_subject: str,
        papers: list[dict[str, Any]],
        manage_url: str | None,
        unsubscribe_url: str | None,
        attachments: list[tuple[str, bytes]] | None = None,
    ) -> None:
        send_reply(
            to_addr=to_addr,
            original_subject=original_subject,
            papers=papers,
            manage_url=manage_url,
            unsubscribe_url=unsubscribe_url,
            attachments=attachments,
        )


class _LinksAdapter:
    def manage_url(self, subscriber_id: int) -> str:
        return build_manage_url(subscriber_id)

    def unsubscribe_url(self, subscriber_id: int) -> str:
        return build_unsubscribe_url(subscriber_id)


def poll_once(backend: InboxBackend, now: datetime | None = None) -> int:
    """Process every unprocessed message currently in the inbox.

    Returns the number of failures / messages left for retry.
    """
    with PdfDownloader() as pdf_fetcher:
        handler = ReplyHandler(
            inbox=backend,
            subscribers=_SubscriberAdapter(),
            replies=_RepliesAdapter(),
            sender=_SenderAdapter(),
            links=_LinksAdapter(),
            caps=ReplyCaps(
                per_sub=REPLY_DAILY_CAP_PER_SUB,
                global_daily=REPLY_DAILY_CAP_GLOBAL,
            ),
            transient_errors=TRANSIENT_ERRORS,
            pdf_fetcher=pdf_fetcher,
        )
        outcomes = handler.poll_once(now=now)
    return sum(
        1
        for o in outcomes
        if o in (ReplyOutcome.SMTP_FAILED, ReplyOutcome.TRANSIENT_ERROR)
    )


def _ping_heartbeat() -> None:
    """GET the healthchecks.io URL, if configured. Never raises."""
    if not HEALTHCHECK_URL_LISTENER:
        return
    try:
        requests.get(HEALTHCHECK_URL_LISTENER, timeout=10)
    except requests.RequestException as exc:
        logger.warning("WARN: heartbeat ping failed: %s", exc)


def run_cycle(backend: InboxBackend) -> None:
    """One loop iteration: poll, heartbeat only if every message was handled, touch /tmp/alive."""
    try:
        if poll_once(backend) == 0:
            _ping_heartbeat()
    except Exception as exc:
        logger.error("ERROR: poll failed: %s", exc)
    ALIVE_FILE.touch(exist_ok=True)


def startup_guard(
    backend: InboxBackend, sleep: Callable[[float], None] = time.sleep
) -> None:
    """Exit with status 1 unless the inbox is verified private."""
    try:
        backend.verify_private()
    except Exception as exc:
        logger.error("ERROR: inbox guard refused to start: %s", exc)
        sleep(POLL_INTERVAL_S)
        sys.exit(1)


def main() -> None:
    # /tmp survives a Docker restart of the same container: clear a stale alive
    # file so a refused start cannot pass the healthcheck.
    ALIVE_FILE.unlink(missing_ok=True)
    init_db()
    backend = create_backend()
    startup_guard(backend)
    ALIVE_FILE.touch(exist_ok=True)
    logger.info(
        "INIT: listener started, backend=%s, polling every %ss",
        backend.__class__.__name__,
        POLL_INTERVAL_S,
    )
    while True:
        run_cycle(backend)
        time.sleep(POLL_INTERVAL_S)


if __name__ == "__main__":
    main()
