"""Aplica reglas de filtro (keywords y autores) y ranking determinista a papers."""

import re
import unicodedata
from datetime import UTC, datetime
from typing import Any

_TOKEN_SPLIT_RE = re.compile(r"[\s-]+")


def _normalize(text: str) -> str:
    """Normalize Unicode text for case-insensitive, NFKC-consistent matching."""
    return unicodedata.normalize("NFKC", text).casefold()


def _compile_keyword_pattern(tokens: list[str]) -> re.Pattern[str]:
    """Build a Unicode word-boundary regex for tokenized keyword with simple plurals."""
    escaped = [re.escape(t) for t in tokens]
    last_raw = tokens[-1]
    if len(last_raw) >= 3 and last_raw[-1].isalpha():
        escaped[-1] = f"{escaped[-1]}(?:e?s)?"
    elif len(last_raw) == 2 and last_raw[-1].isalpha():
        escaped[-1] = f"{escaped[-1]}s?"
    body = r"[\s-]+".join(escaped)
    return re.compile(rf"(?<!\w){body}(?!\w)")


def _dedupe_keywords(raw_keywords: list[str] | None) -> list[tuple[str, re.Pattern[str]]]:
    """Normalize, drop empty/whitespace keywords, and deduplicate preserving order."""
    seen: set[str] = set()
    compiled: list[tuple[str, re.Pattern[str]]] = []
    for raw in raw_keywords or []:
        norm = _normalize(str(raw)).strip()
        if not norm or norm in seen:
            continue
        tokens = [t for t in _TOKEN_SPLIT_RE.split(norm) if t]
        if not tokens:
            continue
        seen.add(norm)
        compiled.append((norm, _compile_keyword_pattern(tokens)))
    return compiled


def _dedupe_authors(raw_authors: list[str] | None) -> list[tuple[str, str]]:
    """Normalize target authors, drop empty/whitespace, and deduplicate preserving order."""
    seen: set[str] = set()
    result: list[tuple[str, str]] = []
    for raw in raw_authors or []:
        display = str(raw).strip()
        norm = _normalize(display)
        if not norm or norm in seen:
            continue
        seen.add(norm)
        result.append((display, norm))
    return result


def _published_sort_key(paper: dict[str, Any]) -> tuple[int, float]:
    """Sort key for descending recency; missing or invalid timestamps sort last."""
    raw = paper.get("published")
    if not raw:
        return (1, 0.0)
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
    except ValueError:
        return (1, 0.0)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return (0, -dt.timestamp())


def _recency_sort_key(paper: dict[str, Any]) -> tuple[int, float, int, str]:
    """Deterministic tie-breaker: recency desc, announce_type 'new' first, arxiv_id asc."""
    pub_flag, neg_epoch = _published_sort_key(paper)
    announce_rank = 0 if paper.get("announce_type") == "new" else 1
    return (pub_flag, neg_epoch, announce_rank, str(paper.get("arxiv_id") or ""))


def rank_papers(papers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Return a new list of papers sorted deterministically by recency and announcement type."""
    return sorted(papers, key=_recency_sort_key)


def apply_filters(
    papers: list[dict[str, Any]], filters: dict[str, Any]
) -> list[dict[str, Any]]:
    """Retorna papers que matchean keywords O autores configurados, ordenados por relevancia.

    Anota cada paper retornado con un campo `match_reason` describiendo
    por que paso el filtro, sin mutar la lista o dicts de entrada.
    """
    compiled_kws = _dedupe_keywords(filters.get("keywords"))
    target_authors = _dedupe_authors(filters.get("authors"))
    if not compiled_kws and not target_authors:
        return []

    scored: list[tuple[tuple[int, int, int, float, int, str], dict[str, Any]]] = []
    for p in papers:
        norm_title = _normalize(str(p.get("title") or ""))
        norm_abstract = _normalize(str(p.get("abstract") or ""))
        norm_authors = [_normalize(str(a or "")) for a in (p.get("authors") or [])]

        kw_hits: list[str] = []
        score = 0
        for norm_kw, pattern in compiled_kws:
            if pattern.search(norm_title):
                kw_hits.append(norm_kw)
                score += 3
            elif pattern.search(norm_abstract):
                kw_hits.append(norm_kw)
                score += 1

        au_hits: list[str] = []
        for display_au, norm_au in target_authors:
            if any(norm_au in author for author in norm_authors):
                au_hits.append(display_au)
                score += 3

        if kw_hits or au_hits:
            reasons: list[str] = list(kw_hits)
            reasons.extend(f"autor:{a}" for a in au_hits)
            distinct_hits = len(kw_hits) + len(au_hits)
            sort_key = (-score, -distinct_hits, *_recency_sort_key(p))
            scored.append((sort_key, {**p, "match_reason": ", ".join(reasons)}))

    scored.sort(key=lambda item: item[0])
    return [paper for _, paper in scored]
