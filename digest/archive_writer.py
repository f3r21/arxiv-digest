"""Archive and public preview writer for the digest service.

Owns the JSON contract written to data/archive/{category}/{YYYY-MM-DD}.json
(consumed read-only by subscriptions/archive_repo.py) and public_digest_preview.json.
"""

import json
import logging
import re
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger("digest")

SAFE_CATEGORY_RE = re.compile(r"^[A-Za-z0-9._-]+$")
ARCHIVE_PAPER_FIELDS = (
    "arxiv_id",
    "title",
    "authors",
    "abstract",
    "categories",
    "published",
    "pdf_url",
    "license",
)


def _is_safe_category(category: str) -> bool:
    return bool(category) and ".." not in category and bool(SAFE_CATEGORY_RE.match(category))


def edition_url(public_base_url: str, primary_category: str, date_str: str) -> str:
    """Canonical URL for a category archive edition."""
    base = public_base_url.rstrip("/")
    if not primary_category:
        return f"{base}/preview"
    return f"{base}/archive/{primary_category}/{date_str}"


class ArchiveWriter:
    """Writes public daily editions and the landing-page preview snapshot."""

    def __init__(self, archive_dir: Path, preview_path: Path) -> None:
        self._archive_dir = archive_dir
        self._preview_path = preview_path

    def write_edition(
        self,
        papers: list[dict[str, Any]],
        issue: int,
        *,
        date_str: str | None = None,
    ) -> int:
        """Write data/archive/{category}/{YYYY-MM-DD}.json grouped by primary category."""
        if not papers:
            return 0
        by_cat: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for p in papers:
            cats = p.get("categories") or []
            if not cats:
                continue
            primary = str(cats[0])
            if not _is_safe_category(primary):
                logger.warning("WARN: skipping unsafe archive category %r", primary)
                continue
            by_cat[primary].append(p)
        if not by_cat:
            return 0

        now = datetime.now(UTC)
        resolved_date = date_str or now.strftime("%Y-%m-%d")
        generated_at = now.isoformat(timespec="seconds")
        archive_root = self._archive_dir.resolve()
        total_written = 0

        for cat, papers_in_cat in by_cat.items():
            cat_dir = (self._archive_dir / cat).resolve()
            if not cat_dir.is_relative_to(archive_root):
                logger.warning("WARN: archive path traversal blocked for %r", cat)
                continue
            cat_dir.mkdir(parents=True, exist_ok=True)
            try:
                (cat_dir / f"{resolved_date}.json").write_text(
                    json.dumps(
                        {
                            "category": cat,
                            "date": resolved_date,
                            "issue": issue,
                            "generated_at": generated_at,
                            "papers": [
                                {
                                    "arxiv_id": p.get("arxiv_id", ""),
                                    "title": p.get("title", ""),
                                    "authors": list(p.get("authors") or []),
                                    "abstract": p.get("abstract", ""),
                                    "categories": list(p.get("categories") or []),
                                    "published": p.get("published", ""),
                                    "pdf_url": p.get("pdf_url", ""),
                                    "license": str(p.get("license") or ""),
                                }
                                for p in papers_in_cat
                            ],
                        },
                        ensure_ascii=False,
                        indent=2,
                    ),
                    encoding="utf-8",
                )
                total_written += 1
            except Exception as exc:
                logger.error("ERROR: archive write %s/%s: %s", cat, resolved_date, exc)

        logger.info(
            "RESULT: archive escrito %d categorias para %s (issue %d)",
            total_written,
            resolved_date,
            issue,
        )
        return total_written

    def write_public_preview(self, issue: int, papers: list[dict[str, Any]]) -> None:
        """Write up to 5 papers from the seed subscriber for /preview."""
        if not papers:
            return
        try:
            self._preview_path.parent.mkdir(parents=True, exist_ok=True)
            self._preview_path.write_text(
                json.dumps(
                    {
                        "issue": issue,
                        "sent_at": datetime.now(UTC).isoformat(timespec="seconds"),
                        "is_mock": False,
                        "papers": [
                            {
                                "arxiv_id": p.get("arxiv_id", ""),
                                "title": p.get("title", ""),
                                "authors": list(p.get("authors") or [])[:5],
                                "abstract": p.get("abstract", ""),
                                "match_reason": p.get("match_reason", ""),
                            }
                            for p in papers[:5]
                        ],
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            logger.info(
                "RESULT: public preview escrito issue=%d papers=%d",
                issue,
                len(papers),
            )
        except Exception as exc:
            logger.error("ERROR: no se pudo escribir public preview: %s", exc)
