"""arXiv RSS client using requests + stdlib ElementTree (no feedparser).

Fetches per-category RSS feeds sequentially with a 3 s etiquette delay,
keeps only 'new' and 'cross' announcements, extracts dc:rights licenses,
and normalizes both modern (YYMM.NNNNN) and legacy (hep-th/9901001) IDs.
"""

import logging
import os
import re
import time
import xml.etree.ElementTree as ET
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC
from email.utils import parsedate_to_datetime
from typing import Any

import requests

logger = logging.getLogger("digest")

ARXIV_RSS_BASE = os.environ.get("ARXIV_RSS_BASE", "https://rss.arxiv.org/rss").rstrip("/")
INTER_REQUEST_DELAY_S = float(os.environ.get("ARXIV_INTER_REQUEST_DELAY_S", "3.0"))

_CONTACT_EMAIL = os.environ.get("ARXIV_CONTACT_EMAIL", "").strip()
USER_AGENT = (
    f"arxiv-digest/1.0 (+https://arxivdaily.ignorelist.com; mailto:{_CONTACT_EMAIL})"
    if _CONTACT_EMAIL
    else "arxiv-digest/1.0 (+https://arxivdaily.ignorelist.com)"
)

_RETRY_DELAYS_SECONDS = (15.0, 30.0, 60.0)
_DEFAULT_TIMEOUT = (10.0, 30.0)
_ALLOWED_ANNOUNCE_TYPES = frozenset({"new", "cross"})

_DC_NS = "http://purl.org/dc/elements/1.1/"
_ARXIV_NS = "http://arxiv.org/schemas/atom"
_ATOM_NS = "http://www.w3.org/2005/Atom"

_VERSION_SUFFIX_RE = re.compile(r"v\d+$")
_DESC_HEADER_RE = re.compile(
    r"^arXiv:\S+\s+Announce\s+Type:\s*([a-z-]+)\s+Abstract:\s*",
    re.IGNORECASE | re.DOTALL,
)
_DESC_TYPE_RE = re.compile(r"Announce\s+Type:\s*([a-z-]+)", re.IGNORECASE)


class ArxivFetchError(RuntimeError):
    """Raised when arXiv RSS fetching or XML parsing fails after retries."""


@dataclass(frozen=True)
class FetchResult:
    """Result of fetching one or more arXiv RSS feeds."""

    papers: list[dict[str, Any]]
    announce_date: str | None


def normalize_arxiv_id(raw: str) -> str:
    """Normalize oai:arXiv.org:..., URLs, and version suffixes to canonical arXiv ID."""
    s = (raw or "").strip()
    if s.startswith("oai:arXiv.org:"):
        s = s[len("oai:arXiv.org:") :]
    elif s.lower().startswith("arxiv:"):
        s = s[len("arxiv:") :]
    for prefix in (
        "https://arxiv.org/abs/",
        "http://arxiv.org/abs/",
        "https://arxiv.org/pdf/",
        "http://arxiv.org/pdf/",
    ):
        if s.startswith(prefix):
            s = s[len(prefix) :]
            break
    if s.endswith(".pdf"):
        s = s[:-4]
    s = _VERSION_SUFFIX_RE.sub("", s)
    return s.strip("/")


def pdf_url_for(arxiv_id: str) -> str:
    """Canonical HTTPS PDF URL for an arXiv identifier."""
    return f"https://arxiv.org/pdf/{arxiv_id}"


def _parse_pub_date(raw: str | None) -> tuple[str | None, str]:
    """Return (YYYY-MM-DD UTC, ISO-8601 UTC) from an RFC-2822 pubDate string."""
    if not raw or not raw.strip():
        return None, ""
    try:
        dt = parsedate_to_datetime(raw.strip())
    except (TypeError, ValueError):
        return None, ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    dt_utc = dt.astimezone(UTC)
    return dt_utc.date().isoformat(), dt_utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def _extract_authors(item: ET.Element) -> list[str]:
    authors: list[str] = []
    for creator in item.findall(f"{{{_DC_NS}}}creator"):
        if not creator.text:
            continue
        for part in creator.text.split(","):
            cleaned = " ".join(part.split())
            if cleaned:
                authors.append(cleaned)
    return authors


def _extract_abstract_and_type(item: ET.Element) -> tuple[str, str]:
    raw_desc = (item.findtext("description") or "").strip()
    announce_el = item.find(f"{{{_ARXIV_NS}}}announce_type")
    announce_type = (announce_el.text or "").strip().lower() if announce_el is not None else ""

    m_header = _DESC_HEADER_RE.match(raw_desc)
    if m_header:
        if not announce_type:
            announce_type = m_header.group(1).lower()
        abstract_raw = raw_desc[m_header.end() :]
    else:
        if not announce_type:
            m_type = _DESC_TYPE_RE.search(raw_desc)
            announce_type = m_type.group(1).lower() if m_type else ""
        abstract_raw = raw_desc

    return " ".join(abstract_raw.split()), announce_type


def parse_rss(xml_text: str) -> FetchResult:
    """Parse an arXiv RSS 2.0 XML document into a FetchResult."""
    try:
        root = ET.fromstring(xml_text)  # noqa: S314  # HTTPS arXiv RSS on Python 3.14 expat
    except ET.ParseError as exc:
        raise ArxivFetchError(f"invalid arXiv RSS XML: {exc}") from exc

    channel = root.find("channel")
    if channel is None:
        raise ArxivFetchError("arXiv RSS XML missing <channel>")

    announce_date, _ = _parse_pub_date(
        channel.findtext("pubDate") or channel.findtext("lastBuildDate")
    )

    papers: list[dict[str, Any]] = []
    for item in channel.findall("item"):
        abstract, announce_type = _extract_abstract_and_type(item)
        if announce_type and announce_type not in _ALLOWED_ANNOUNCE_TYPES:
            continue

        raw_id = item.findtext("guid") or item.findtext("link") or ""
        arxiv_id = normalize_arxiv_id(raw_id)
        if not arxiv_id:
            continue

        title = " ".join((item.findtext("title") or "").split())
        authors = _extract_authors(item)

        cats: list[str] = []
        seen_cats: set[str] = set()
        for cat_el in item.findall("category"):
            code = (cat_el.text or "").strip()
            if code and code not in seen_cats:
                seen_cats.add(code)
                cats.append(code)

        rights_el = item.find(f"{{{_DC_NS}}}rights")
        license_uri = (rights_el.text or "").strip() if rights_el is not None else ""

        _, item_iso = _parse_pub_date(item.findtext("pubDate"))
        if not item_iso and announce_date:
            item_iso = f"{announce_date}T00:00:00Z"

        papers.append({
            "arxiv_id": arxiv_id,
            "title": title,
            "authors": authors,
            "abstract": abstract,
            "published": item_iso,
            "pdf_url": pdf_url_for(arxiv_id),
            "categories": cats,
            "license": license_uri,
            "announce_type": announce_type or "new",
        })

    return FetchResult(papers=papers, announce_date=announce_date)


def parse_atom(xml_text: str) -> list[dict[str, Any]]:
    """Parse an Atom XML feed (legacy export API format) into paper dicts."""
    try:
        root = ET.fromstring(xml_text)  # noqa: S314  # HTTPS arXiv Atom on Python 3.14 expat
    except ET.ParseError as exc:
        raise ArxivFetchError(f"invalid arXiv Atom XML: {exc}") from exc

    ns = f"{{{_ATOM_NS}}}"
    papers: list[dict[str, Any]] = []
    for entry in root.findall(f"{ns}entry"):
        arxiv_id = normalize_arxiv_id(entry.findtext(f"{ns}id") or "")
        if not arxiv_id:
            continue
        title = " ".join((entry.findtext(f"{ns}title") or "").split())
        abstract = " ".join((entry.findtext(f"{ns}summary") or "").split())
        authors = [
            " ".join((a.findtext(f"{ns}name") or "").split())
            for a in entry.findall(f"{ns}author")
            if (a.findtext(f"{ns}name") or "").strip()
        ]
        published = (entry.findtext(f"{ns}published") or "").strip()
        pdf_url = ""
        for link in entry.findall(f"{ns}link"):
            if link.attrib.get("type") == "application/pdf" and link.attrib.get("href"):
                pdf_url = link.attrib["href"].strip()
                break
        if not pdf_url:
            pdf_url = pdf_url_for(arxiv_id)
        categories = [
            c.attrib["term"].strip()
            for c in entry.findall(f"{ns}category")
            if c.attrib.get("term", "").strip()
        ]
        papers.append({
            "arxiv_id": arxiv_id,
            "title": title,
            "authors": authors,
            "abstract": abstract,
            "published": published,
            "pdf_url": pdf_url,
            "categories": categories,
            "license": "",
        })
    return papers


def _parse_retry_after(header_value: str | None, default_delay: float) -> float:
    if not header_value:
        return default_delay
    try:
        seconds = float(header_value.strip())
    except ValueError:
        return default_delay
    return max(1.0, min(seconds, 120.0))


def _fetch_rss_category(
    url: str,
    *,
    session: requests.Session,
    timeout: tuple[float, float] = _DEFAULT_TIMEOUT,
    retry_delays: tuple[float, ...] = _RETRY_DELAYS_SECONDS,
    sleep: Callable[[float], None] = time.sleep,
) -> FetchResult:
    """Fetch and parse one category RSS feed with retry on transient errors."""
    last_err: str = "unknown error"
    pending_delay = 0.0
    total_attempts = 1 + len(retry_delays)
    for attempt in range(total_attempts):
        if pending_delay > 0:
            logger.warning(
                "PROFILE: arxiv blip — retry %d/%d en %.1fs",
                attempt,
                len(retry_delays),
                pending_delay,
            )
            sleep(pending_delay)

        default_next = retry_delays[attempt] if attempt < len(retry_delays) else 0.0
        try:
            resp = session.get(
                url,
                headers={"User-Agent": USER_AGENT},
                timeout=timeout,
            )
        except requests.RequestException as exc:
            last_err = str(exc)
            logger.warning("PROFILE: arxiv request error intento %d: %s", attempt + 1, exc)
            pending_delay = default_next
            continue

        if resp.status_code == 200:
            try:
                return parse_rss(resp.text)
            except ArxivFetchError as exc:
                last_err = str(exc)
                logger.warning("PROFILE: arxiv XML invalido intento %d: %s", attempt + 1, exc)
                pending_delay = default_next
                continue

        if resp.status_code == 429 or 500 <= resp.status_code < 600:
            last_err = f"HTTP {resp.status_code}"
            pending_delay = _parse_retry_after(
                resp.headers.get("Retry-After"), default_next
            )
            logger.warning(
                "PROFILE: arxiv HTTP %d intento %d",
                resp.status_code,
                attempt + 1,
            )
            continue

        raise ArxivFetchError(
            f"arXiv RSS returned non-retryable HTTP {resp.status_code} for {url}"
        )

    raise ArxivFetchError(f"arXiv RSS failed after {len(retry_delays)} retries: {last_err}")


def fetch_rss_papers(
    categories: list[str],
    *,
    max_results: int = 0,  # unused legacy kwarg kept for caller compatibility
    session: requests.Session | None = None,
    inter_request_delay_s: float | None = None,
    sleep: Callable[[float], None] = time.sleep,
    retry_delays: tuple[float, ...] = _RETRY_DELAYS_SECONDS,
) -> FetchResult:
    """Fetch per-category arXiv RSS feeds sequentially, deduplicated by arxiv_id."""
    _ = max_results
    if not categories:
        raise ValueError("fetch_rss_papers requiere al menos una categoria")

    delay = INTER_REQUEST_DELAY_S if inter_request_delay_s is None else inter_request_delay_s
    own_session = session is None
    sess = session or requests.Session()
    deduped: dict[str, dict[str, Any]] = {}
    announce_dates: list[str] = []

    logger.info("PROFILE: query arxiv RSS categories=%s", ",".join(categories))
    try:
        for idx, cat in enumerate(categories):
            if idx > 0 and delay > 0:
                sleep(delay)
            url = f"{ARXIV_RSS_BASE}/{cat}"
            res = _fetch_rss_category(
                url, session=sess, retry_delays=retry_delays, sleep=sleep
            )
            if res.announce_date:
                announce_dates.append(res.announce_date)
            for paper in res.papers:
                aid = paper["arxiv_id"]
                existing = deduped.get(aid)
                if existing is None:
                    deduped[aid] = dict(paper, categories=list(paper["categories"]))
                else:
                    merged_cats = list(existing["categories"])
                    for c in paper["categories"]:
                        if c not in merged_cats:
                            merged_cats.append(c)
                    existing["categories"] = merged_cats
                    if not existing.get("license") and paper.get("license"):
                        existing["license"] = paper["license"]
    finally:
        if own_session:
            sess.close()

    papers = list(deduped.values())
    latest_date = max(announce_dates) if announce_dates else None
    logger.info("PROFILE: fetched %d unique papers (announce_date=%s)", len(papers), latest_date)
    return FetchResult(papers=papers, announce_date=latest_date)


def fetch_papers(categories: list[str], max_results: int = 200) -> list[dict[str, Any]]:
    """Convenience wrapper returning just the deduplicated paper list."""
    return fetch_rss_papers(categories, max_results=max_results).papers
