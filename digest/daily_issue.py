"""Deep module for daily digest issue orchestration.

Coordinates subscriber loading, arXiv fetching, archive writing, per-subscriber
filtering, deduplicated translation, SMTP delivery, and atomic persistence
(snapshot + seen marks recorded only after SMTP accepts the message).
"""

import logging
import smtplib
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, Protocol

from arxiv_client import ArxivFetchError, FetchResult
from email_sender import SubscriberView
from filter_engine import apply_filters, rank_papers
from subscriber_repo import Subscriber
from summary import extract_summary

logger = logging.getLogger("digest")

TOP_FULL_PAPERS = 3

_SMTP_QUOTA_CODES = frozenset({450, 451, 452, 550})
_SMTP_QUOTA_INDICATORS = (
    "quota",
    "rate limit",
    "ratelimit",
    "too many",
    "daily limit",
    "sending limit",
    "limit exceeded",
    "exceeded",
)


def _decode_smtp_error(err: bytes | str) -> str:
    if isinstance(err, bytes):
        return err.decode("utf-8", errors="replace")
    return str(err)


def _is_quota_code_and_msg(code: int, msg: bytes | str) -> bool:
    if code == 429:
        return True
    if code in _SMTP_QUOTA_CODES:
        lowered = _decode_smtp_error(msg).lower()
        return any(ind in lowered for ind in _SMTP_QUOTA_INDICATORS)
    return False


def is_smtp_quota_error(exc: BaseException) -> bool:
    """Return True if exc is an SMTP quota or rate-limit response."""
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return any(
            _is_quota_code_and_msg(code, msg)
            for code, msg in exc.recipients.values()
        )
    if isinstance(exc, smtplib.SMTPResponseException):
        return _is_quota_code_and_msg(exc.smtp_code, exc.smtp_error)
    return False


@dataclass(frozen=True)
class SelectionResult:
    """Selected papers for a subscriber and count of omitted matched papers."""

    papers: list[dict[str, Any]]
    omitted: int


@dataclass(frozen=True)
class IssueReport:
    """Outcome summary of one daily digest run."""

    issue: int | None
    status: Literal[
        "no_subscribers",
        "no_papers",
        "no_announcement",
        "fetch_error",
        "ok",
        "partial_failure",
    ]
    sent_count: int
    failed_count: int
    total_papers_sent: int
    pruned_seen: int
    quota_exceeded: bool = False


class ArxivSource(Protocol):
    def fetch(
        self, categories: list[str], max_results: int
    ) -> FetchResult | list[dict[str, Any]]: ...


class SubscriberStore(Protocol):
    def list_active_subscribers(self) -> list[Subscriber]: ...
    def get_unseen_for(self, subscriber_id: int, arxiv_ids: list[str]) -> set[str]: ...
    def next_issue_number(self) -> int: ...
    def record_delivery(
        self, subscriber_id: int, issue: int, papers: list[dict[str, Any]]
    ) -> bool: ...
    def finalize_issue(
        self, issue: int, subscriber_count: int, total_papers_sent: int
    ) -> None: ...
    def prune_seen_older_than(self, days: int) -> int: ...


class DigestSender(Protocol):
    def send(
        self,
        subscriber: SubscriberView,
        papers: list[dict[str, Any]],
        issue: int,
        *,
        omitted: int = 0,
    ) -> None: ...


class PaperTranslator(Protocol):
    def translate_papers(self, papers: list[dict[str, Any]]) -> list[dict[str, Any]]: ...


class Healthcheck(Protocol):
    def ping(self, status: str, body: str | None = None) -> None: ...


class ArchiveStore(Protocol):
    def write_edition(
        self,
        papers: list[dict[str, Any]],
        issue: int,
        *,
        date_str: str | None = None,
    ) -> int: ...
    def write_public_preview(self, issue: int, papers: list[dict[str, Any]]) -> None: ...


def filter_within_retention(
    papers: list[dict[str, Any]],
    retention_days: int = 30,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Drop papers published before the seen-marks retention window."""
    cutoff = (now or datetime.now(UTC)) - timedelta(days=retention_days)
    kept: list[dict[str, Any]] = []
    for p in papers:
        try:
            published = datetime.fromisoformat(
                str(p.get("published", "")).replace("Z", "+00:00")
            )
        except ValueError:
            kept.append(p)
            continue
        if published.tzinfo is None:
            published = published.replace(tzinfo=UTC)
        if published >= cutoff:
            kept.append(p)
    return kept


def select_papers_with_omitted(
    sub: Subscriber,
    candidates: list[dict[str, Any]],
    get_unseen: Callable[[int, list[str]], set[str]],
) -> SelectionResult:
    """Filter, rank, and cap candidates for a subscriber, returning omitted count."""
    sub_cats = set(sub.categories)
    in_cats = [p for p in candidates if sub_cats.intersection(p.get("categories", []))]
    if not in_cats:
        return SelectionResult(papers=[], omitted=0)
    candidate_ids = [p["arxiv_id"] for p in in_cats]
    unseen_ids = get_unseen(sub.id, candidate_ids)
    unseen = [p for p in in_cats if p["arxiv_id"] in unseen_ids]
    if not unseen:
        return SelectionResult(papers=[], omitted=0)
    if sub.keywords:
        ranked = apply_filters(unseen, {"keywords": sub.keywords, "authors": []})
    else:
        ranked = [dict(p, match_reason="categoria") for p in rank_papers(unseen)]
    cap = max(0, sub.max_papers)
    picked = ranked[:cap]
    omitted = max(0, len(ranked) - len(picked))
    return SelectionResult(papers=picked, omitted=omitted)


def select_papers_for_subscriber(
    sub: Subscriber,
    candidates: list[dict[str, Any]],
    get_unseen: Callable[[int, list[str]], set[str]],
) -> list[dict[str, Any]]:
    """Filter candidates by subscriber categories, unseen marks, keywords, and cap."""
    return select_papers_with_omitted(sub, candidates, get_unseen).papers


def _attach_compact_summaries(
    picked_by_sub: list[tuple[Subscriber, list[dict[str, Any]]]],
) -> list[tuple[Subscriber, list[dict[str, Any]]]]:
    """Attach extractive summaries to rank #4+ papers while preserving original abstracts."""
    out: list[tuple[Subscriber, list[dict[str, Any]]]] = []
    for sub, picked in picked_by_sub:
        updated: list[dict[str, Any]] = []
        for idx, p in enumerate(picked):
            copy = dict(p)
            if idx < TOP_FULL_PAPERS:
                copy.pop("summary", None)
            else:
                copy["summary"] = extract_summary(
                    p.get("abstract", ""), keywords=sub.keywords
                )
            updated.append(copy)
        out.append((sub, updated))
    return out


def _translate_unique_papers(
    picked_by_sub: list[tuple[Subscriber, list[dict[str, Any]]]],
    translator: PaperTranslator,
) -> list[tuple[Subscriber, list[dict[str, Any]]]]:
    """Translate deduplicated papers once per run, prioritizing Top 3 full over #4+ compact."""
    full_by_key: dict[tuple[str, str, str], dict[str, Any]] = {}
    compact_by_key: dict[tuple[str, str, str], dict[str, Any]] = {}

    for _, papers in picked_by_sub:
        for idx, p in enumerate(papers):
            aid = p.get("arxiv_id", "")
            if not aid:
                continue
            if idx < TOP_FULL_PAPERS:
                key = (aid, "full", "")
                if key not in full_by_key:
                    item = dict(p)
                    item.pop("summary", None)
                    full_by_key[key] = item
            else:
                summary_text = str(p.get("summary", ""))
                key = (aid, "compact", summary_text)
                if key not in compact_by_key:
                    item = dict(p)
                    item["summary"] = summary_text
                    compact_by_key[key] = item

    batch_keys = list(full_by_key.keys()) + list(compact_by_key.keys())
    batch_items = list(full_by_key.values()) + list(compact_by_key.values())
    if not batch_items:
        return picked_by_sub

    translated_list = translator.translate_papers(batch_items)
    translated_by_key = dict(zip(batch_keys, translated_list, strict=True))

    out: list[tuple[Subscriber, list[dict[str, Any]]]] = []
    for sub, papers in picked_by_sub:
        mapped: list[dict[str, Any]] = []
        for idx, p in enumerate(papers):
            aid = p.get("arxiv_id", "")
            is_full = idx < TOP_FULL_PAPERS
            key = (
                (aid, "full", "")
                if is_full
                else (aid, "compact", str(p.get("summary", "")))
            )
            tr = translated_by_key.get(key) if aid else None
            if tr is not None:
                merged = dict(p)
                merged["title"] = tr.get("title", p.get("title", ""))
                if is_full:
                    merged["abstract"] = tr.get("abstract", p.get("abstract", ""))
                else:
                    merged["summary"] = tr.get("summary", p.get("summary", ""))
                mapped.append(merged)
            else:
                mapped.append(p)
        out.append((sub, mapped))
    return out


def run_daily_issue(
    *,
    store: SubscriberStore,
    arxiv: ArxivSource,
    sender: DigestSender,
    archive: ArchiveStore,
    healthcheck: Healthcheck,
    translator: PaperTranslator | None = None,
    select_fn: (
        Callable[[Subscriber, list[dict[str, Any]]], SelectionResult | list[dict[str, Any]]]
        | None
    ) = None,
    max_results: int = 200,
    seed_subscriber_id: int = 1,
    retention_days: int = 30,
    ping_fail_on_fetch_error: bool = True,
) -> IssueReport:
    """Execute one complete daily digest run and return an IssueReport."""
    healthcheck.ping("start")
    subs = store.list_active_subscribers()
    if not subs:
        logger.info("RESULT: no hay suscriptores activos; skip")
        healthcheck.ping("ok")
        return IssueReport(
            issue=None,
            status="no_subscribers",
            sent_count=0,
            failed_count=0,
            total_papers_sent=0,
            pruned_seen=0,
        )

    union_cats = sorted({c for s in subs for c in s.categories})
    logger.info(
        "PROFILE: %d suscriptores, %d categorias union",
        len(subs),
        len(union_cats),
    )
    try:
        fetched = arxiv.fetch(union_cats, max_results=max_results)
    except ArxivFetchError as exc:
        logger.error("ERROR: arXiv fetch failed: %s", exc)
        if ping_fail_on_fetch_error:
            healthcheck.ping("fail", body=f"error=arxiv_fetch {exc}")
        return IssueReport(
            issue=None,
            status="fetch_error",
            sent_count=0,
            failed_count=0,
            total_papers_sent=0,
            pruned_seen=0,
        )

    if isinstance(fetched, FetchResult):
        raw = fetched.papers
        announce_date = fetched.announce_date
    else:
        raw = fetched
        announce_date = None

    if not raw:
        logger.info("RESULT: sin anuncio de arXiv hoy (feed vacio sin error); skip")
        healthcheck.ping("ok", body="status=no_announcement")
        return IssueReport(
            issue=None,
            status="no_announcement",
            sent_count=0,
            failed_count=0,
            total_papers_sent=0,
            pruned_seen=0,
        )

    # Reserve the issue number once raw papers are fetched: it numbers the public
    # archive edition even if 0 subscribers match after filtering.
    issue = store.next_issue_number()
    archive.write_edition(raw, issue, date_str=announce_date)
    candidates = filter_within_retention(raw, retention_days=retention_days)

    picker = select_fn or (
        lambda sub, cands: select_papers_with_omitted(sub, cands, store.get_unseen_for)
    )
    picked_by_sub: list[tuple[Subscriber, list[dict[str, Any]]]] = []
    omitted_by_sub: dict[int, int] = {}
    for sub in subs:
        selection = picker(sub, candidates)
        if isinstance(selection, SelectionResult):
            picked = selection.papers
            omitted = max(0, selection.omitted)
        else:
            picked = selection
            omitted = 0
        if not picked:
            logger.info("PROFILE: sub id=%d has 0 new papers after filtering", sub.id)
            continue
        picked_by_sub.append((sub, picked))
        omitted_by_sub[sub.id] = omitted

    if picked_by_sub:
        picked_by_sub = _attach_compact_summaries(picked_by_sub)

    if translator is not None and picked_by_sub:
        picked_by_sub = _translate_unique_papers(picked_by_sub, translator)

    total_sent = 0
    sent_count = 0
    failed_count = 0
    quota_exceeded = False

    for idx, (sub, picked) in enumerate(picked_by_sub):
        try:
            # Send first; persist only what the subscriber actually received,
            # so a reply never maps onto a digest that never arrived.
            sender.send(
                SubscriberView(id=sub.id, email=sub.email, categories=sub.categories),
                picked,
                issue,
                omitted=omitted_by_sub.get(sub.id, 0),
            )
            recorded = store.record_delivery(sub.id, issue, picked)
            if not recorded:
                logger.info(
                    "PROFILE: sub id=%d unsubscribed mid-run; delivery state skipped",
                    sub.id,
                )
            total_sent += len(picked)
            sent_count += 1
            if recorded and sub.id == seed_subscriber_id:
                archive.write_public_preview(issue, picked)
        except Exception as exc:
            failed_count += 1
            # SMTP errors often quote the recipient; keep the address out of logs.
            reason = str(exc).replace(sub.email, f"<sub id={sub.id}>")
            if is_smtp_quota_error(exc):
                quota_exceeded = True
                remaining = len(picked_by_sub) - idx - 1
                failed_count += remaining
                logger.error(
                    "ERROR: SMTP quota/rate limit hit on sub id=%d "
                    "(aborting %d remaining): %s: %s",
                    sub.id,
                    remaining,
                    type(exc).__name__,
                    reason,
                )
                break
            logger.error(
                "ERROR: sub id=%d failed: %s: %s",
                sub.id,
                type(exc).__name__,
                reason,
            )

    store.finalize_issue(issue, sent_count, total_sent)
    logger.info(
        "RESULT: issue %d cerrado; %d suscriptores recibieron %d papers en total",
        issue,
        sent_count,
        total_sent,
    )
    pruned = 0
    try:
        pruned = store.prune_seen_older_than(retention_days)
        logger.info(
            "RESULT: pruned %d seen marks older than %d days",
            pruned,
            retention_days,
        )
    except Exception as exc:
        logger.error("ERROR: seen marks prune failed: %s", exc)

    summary = (
        f"issue={issue} sent={sent_count} failed={failed_count} "
        f"papers={total_sent}"
    )
    if quota_exceeded:
        summary += " quota_exceeded=1"
    if failed_count:
        logger.error("ERROR: digest run had failed sends: %s", summary)
        healthcheck.ping("fail", body=summary)
        status: Literal["ok", "partial_failure"] = "partial_failure"
    else:
        healthcheck.ping("ok", body=summary)
        status = "ok"

    return IssueReport(
        issue=issue,
        status=status,
        sent_count=sent_count,
        failed_count=failed_count,
        total_papers_sent=total_sent,
        pruned_seen=pruned,
        quota_exceeded=quota_exceeded,
    )
