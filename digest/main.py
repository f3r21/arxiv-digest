"""Daemon principal del digest. Multi-suscriptor.

Wiring entrypoint for daily_issue.run_daily_issue plus the schedule loop.
"""

import logging
import os
import time
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

import schedule
import subscriber_repo
from archive_writer import ArchiveWriter
from arxiv_client import FetchResult, fetch_rss_papers
from daily_issue import (
    IssueReport,
    filter_within_retention,
    run_daily_issue,
    select_papers_for_subscriber,
)
from email_sender import SubscriberView, send_digest_to
from subscriber_repo import (
    Subscriber,
    finalize_issue,
    get_unseen_for,
    issue_started_since,
    list_active_subscribers,
    next_issue_number,
    prune_seen_older_than,
    record_delivery,
)
from translation import build_translation_service

logger = logging.getLogger("digest")
logging.basicConfig(
    level=logging.INFO,
    # Each message carries its own tag (INIT:, RESULT:, ...); no fixed prefix.
    format="%(asctime)s %(name)s %(message)s",
)

DIGEST_HOUR = os.environ.get("DIGEST_HOUR", "07:00")
ARXIV_MAX_RESULTS = int(os.environ.get("ARXIV_MAX_RESULTS", "200"))
ARXIV_RETRY_DELAY_MINUTES = int(os.environ.get("ARXIV_RETRY_DELAY_MINUTES", "60"))
RETRY_JOB_TAG = "arxiv-retry"
ALIVE_FILE = Path("/tmp/alive")  # noqa: S108  # Docker healthcheck sentinel inside container
PUBLIC_PREVIEW_PATH = Path("/app/data/public_digest_preview.json")
ARCHIVE_DIR = Path("/app/data/archive")
SEED_SUBSCRIBER_ID = 1  # convencion: el seed siempre es id=1 (creado por subscriptions startup)
HEALTHCHECK_URL = os.environ.get("HEALTHCHECK_URL", "").strip()
# Seen marks older than this are pruned, and papers published before this
# window are never sent, so a pruned mark cannot cause a re-send.
SEEN_RETENTION_DAYS = 30


def _ping_healthcheck(status: str = "ok", body: str | None = None) -> None:
    """Report start/ok/fail to healthchecks.io."""
    if not HEALTHCHECK_URL:
        return
    suffix = "" if status == "ok" else f"/{status}"
    data = body.encode("utf-8") if body is not None else None
    try:
        # HEALTHCHECK_URL is operator-configured (healthchecks.io https endpoint).
        req = urllib.request.Request(HEALTHCHECK_URL + suffix, data=data)  # noqa: S310
        urllib.request.urlopen(req, timeout=10)  # noqa: S310
    except Exception as exc:
        logger.warning("WARN: healthcheck ping (%s) failed: %s", status, exc)


def _within_seen_retention(papers: list[dict]) -> list[dict]:
    return filter_within_retention(papers, retention_days=SEEN_RETENTION_DAYS)


def _papers_for_subscriber(sub: Subscriber, raw: list[dict]) -> list[dict]:
    return select_papers_for_subscriber(sub, raw, get_unseen_for)


# Kept as a module-level hook so tests can monkeypatch main.fetch_papers.
fetch_papers = fetch_rss_papers


class _ArxivAdapter:
    def fetch(
        self, categories: list[str], max_results: int
    ) -> FetchResult | list[dict[str, Any]]:
        return fetch_papers(categories, max_results=max_results)


class _RepoAdapter:
    def list_active_subscribers(self) -> list[Subscriber]:
        return list_active_subscribers()

    def get_unseen_for(self, subscriber_id: int, arxiv_ids: list[str]) -> set[str]:
        return get_unseen_for(subscriber_id, arxiv_ids)

    def next_issue_number(self) -> int:
        return next_issue_number()

    def record_delivery(
        self, subscriber_id: int, issue: int, papers: list[dict[str, Any]]
    ) -> bool:
        return record_delivery(subscriber_id, issue, papers)

    def finalize_issue(
        self, issue: int, subscriber_count: int, total_papers_sent: int
    ) -> None:
        finalize_issue(issue, subscriber_count, total_papers_sent)

    def prune_seen_older_than(self, days: int) -> int:
        return prune_seen_older_than(days)


class _SenderAdapter:
    def send(
        self,
        subscriber: SubscriberView,
        papers: list[dict[str, Any]],
        issue: int,
        *,
        omitted: int = 0,
    ) -> None:
        send_digest_to(subscriber, papers, issue, omitted=omitted)


class _HealthcheckAdapter:
    def ping(self, status: str, body: str | None = None) -> None:
        _ping_healthcheck(status, body=body)


def _run_deferred_retry() -> object:
    """Single deferred arXiv retry after a transient fetch failure."""
    logger.info("INIT: running deferred arXiv retry")
    try:
        run_digest(allow_deferred_retry=False)
    except Exception as exc:
        logger.error("ERROR: deferred arXiv retry failed: %s", exc)
    return schedule.CancelJob


def _schedule_deferred_retry() -> None:
    schedule.clear(RETRY_JOB_TAG)
    schedule.every(ARXIV_RETRY_DELAY_MINUTES).minutes.do(_run_deferred_retry).tag(
        RETRY_JOB_TAG
    )
    logger.warning(
        "WARN: arXiv fetch failed; scheduled one retry in %d minutes",
        ARXIV_RETRY_DELAY_MINUTES,
    )


def run_digest(*, allow_deferred_retry: bool = False) -> IssueReport:
    """Ciclo completo: 1 fetch arXiv -> N filtros/emails -> 1 finalize_issue."""
    translator = build_translation_service(subscriber_repo.DATA_DIR)
    archive = ArchiveWriter(ARCHIVE_DIR, PUBLIC_PREVIEW_PATH)
    report = run_daily_issue(
        store=_RepoAdapter(),
        arxiv=_ArxivAdapter(),
        sender=_SenderAdapter(),
        archive=archive,
        healthcheck=_HealthcheckAdapter(),
        translator=translator,
        max_results=ARXIV_MAX_RESULTS,
        seed_subscriber_id=SEED_SUBSCRIBER_ID,
        retention_days=SEEN_RETENTION_DAYS,
        ping_fail_on_fetch_error=not allow_deferred_retry,
    )
    if allow_deferred_retry and report.status == "fetch_error":
        _schedule_deferred_retry()
    return report


def catch_up_if_missed(now: datetime | None = None) -> bool:
    """Run today's digest if its scheduled time has passed and it has not run."""
    now = now or datetime.now()
    if now.tzinfo is None:
        now = now.astimezone()  # naive means local time (TZ env)
    hour, minute = (int(x) for x in DIGEST_HOUR.split(":")[:2])
    scheduled = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if now < scheduled:
        return False
    if issue_started_since(scheduled):
        return False
    logger.info(
        "INIT: started after %s and no digest since; running catch-up",
        DIGEST_HOUR,
    )
    run_digest()
    return True


def main() -> None:
    ALIVE_FILE.touch(exist_ok=True)
    _ = subscriber_repo  # keep module loaded for runtime/tests
    if os.environ.get("RUN_NOW", "0") == "1":
        logger.info("INIT: RUN_NOW=1, ejecutando digest inmediato")
        try:
            run_digest()
        except Exception as exc:
            logger.error("ERROR: RUN_NOW digest fallo: %s", exc)
    else:
        try:
            catch_up_if_missed()
        except Exception as exc:
            logger.error("ERROR: catch-up digest failed: %s", exc)
    schedule.every().day.at(DIGEST_HOUR).do(run_digest, allow_deferred_retry=True)
    logger.info("INIT: scheduler arrancado, proximo digest a las %s", DIGEST_HOUR)
    while True:
        schedule.run_pending()
        ALIVE_FILE.touch(exist_ok=True)
        time.sleep(30)


if __name__ == "__main__":
    main()
