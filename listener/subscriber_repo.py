"""Read-only access to subscribers.db from the listener.

Only a missing table (subscriptions has not created the schema yet) counts as
"no match". Any other SQLite error, such as "database is locked", propagates so
the caller leaves the message unprocessed for the next poll.
"""

import json
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DATA_DIR = Path("/app/data")
DB_PATH = DATA_DIR / "subscribers.db"
BUSY_TIMEOUT_S = 10.0


@dataclass(frozen=True)
class Subscriber:
    id: int
    email: str


@dataclass(frozen=True)
class DigestSnapshot:
    issue: int | None
    papers: list[dict[str, Any]]


@contextmanager
def _conn() -> Iterator[sqlite3.Connection]:
    uri = f"{DB_PATH.resolve().as_uri()}?mode=ro"
    c = sqlite3.connect(uri, uri=True, timeout=BUSY_TIMEOUT_S)
    try:
        c.execute("PRAGMA query_only = ON")
        c.row_factory = sqlite3.Row
        yield c
    finally:
        c.close()


def _is_missing_table(exc: sqlite3.OperationalError) -> bool:
    return str(exc).startswith("no such table")


def find_by_email(email: str) -> Subscriber | None:
    email_norm = (email or "").strip().lower()
    if not email_norm or not DB_PATH.exists():
        return None
    try:
        with _conn() as c:
            row = c.execute(
                "SELECT id, email FROM subscribers "
                "WHERE email = ? AND unsubscribed_at IS NULL",
                (email_norm,),
            ).fetchone()
    except sqlite3.OperationalError as exc:
        if _is_missing_table(exc):
            return None
        raise
    if not row:
        return None
    return Subscriber(id=int(row["id"]), email=str(row["email"]))


def get_last_digest_snapshot(subscriber_id: int) -> DigestSnapshot | None:
    """Return the latest digest snapshot (issue + papers) for a subscriber, or None."""
    if not DB_PATH.exists():
        return None
    try:
        with _conn() as c:
            row = c.execute(
                "SELECT issue, papers_json FROM subscriber_last_digest WHERE subscriber_id = ?",
                (subscriber_id,),
            ).fetchone()
    except sqlite3.OperationalError as exc:
        if _is_missing_table(exc):
            return None
        raise
    if not row:
        return None
    try:
        papers = json.loads(row["papers_json"])
    except (ValueError, TypeError):
        return None
    if not isinstance(papers, list) or not papers:
        return None
    raw_issue = row["issue"]
    issue: int | None = None
    if raw_issue is not None:
        try:
            issue = int(raw_issue)
        except (ValueError, TypeError):
            issue = None
    return DigestSnapshot(issue=issue, papers=papers)


def get_last_digest_for(subscriber_id: int) -> list[dict[str, Any]]:
    snapshot = get_last_digest_snapshot(subscriber_id)
    return list(snapshot.papers) if snapshot is not None else []
