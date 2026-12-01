"""Read-only acceso al archive publico en /app/data/archive/.

El digest service escribe data/archive/{category}/{YYYY-MM-DD}.json en cada
corrida. Este modulo provee helpers para enumerar/leer esos archivos desde
el servicio subscriptions, que es quien expone /archive/* y /sitemap.xml.
"""

import json
import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger("subscriptions")

ARCHIVE_DIR = Path("/app/data/archive")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
SAFE_CATEGORY_RE = re.compile(r"^[A-Za-z0-9._-]+$")


@dataclass(frozen=True)
class ArchiveEdition:
    category: str
    date_str: str  # YYYY-MM-DD
    issue: int
    generated_at: str
    papers: list[dict]


def _resolve_category_dir(category: str) -> Path | None:
    """Resolve ARCHIVE_DIR / category, rejecting traversal or invalid names."""
    if not category or ".." in category or not SAFE_CATEGORY_RE.match(category):
        return None
    root = ARCHIVE_DIR.resolve()
    cat_dir = (ARCHIVE_DIR / category).resolve()
    if not cat_dir.is_relative_to(root):
        return None
    return cat_dir


def edition_url(public_base_url: str, category: str, date_str: str) -> str:
    """Canonical URL for a category archive edition."""
    return f"{public_base_url.rstrip('/')}/archive/{category}/{date_str}"


def feed_url(public_base_url: str, category: str) -> str:
    """Canonical URL for a category Atom feed."""
    return f"{public_base_url.rstrip('/')}/archive/{category}/feed.xml"


def list_categories() -> list[tuple[str, int]]:
    """Lista (category, num_editions) para todas las categorias con archive.

    Ordenada por num_editions desc, despues alfabetica.
    """
    if not ARCHIVE_DIR.exists():
        return []
    result: list[tuple[str, int]] = []
    for cat_dir in sorted(ARCHIVE_DIR.iterdir()):
        if not cat_dir.is_dir():
            continue
        n = sum(1 for f in cat_dir.glob("*.json"))
        if n > 0:
            result.append((cat_dir.name, n))
    return sorted(result, key=lambda x: (-x[1], x[0]))


def list_editions(category: str, limit: int | None = None) -> list[str]:
    """Lista YYYY-MM-DD dates para una categoria, ordenada desc (mas reciente primero)."""
    cat_dir = _resolve_category_dir(category)
    if cat_dir is None or not cat_dir.is_dir():
        return []
    dates = []
    for f in cat_dir.glob("*.json"):
        stem = f.stem
        if DATE_RE.match(stem):
            dates.append(stem)
    dates.sort(reverse=True)
    if limit:
        dates = dates[:limit]
    return dates


def load_edition(category: str, date_str: str) -> ArchiveEdition | None:
    """Lee la edicion (category, date). None si no existe, invalida o corrupta."""
    if not DATE_RE.match(date_str):
        return None
    cat_dir = _resolve_category_dir(category)
    if cat_dir is None:
        return None
    path = cat_dir / f"{date_str}.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        logger.warning("WARN: archive load %s/%s fallo: %s", category, date_str, exc)
        return None
    return ArchiveEdition(
        category=str(data.get("category") or category),
        date_str=str(data.get("date") or date_str),
        issue=int(data.get("issue") or 0),
        generated_at=str(data.get("generated_at") or ""),
        papers=list(data.get("papers") or []),
    )


def iter_all_editions() -> Iterator[tuple[str, str]]:
    """Genera (category, date_str) para TODAS las ediciones (para sitemap)."""
    for cat, _ in list_categories():
        for date_str in list_editions(cat):
            yield cat, date_str
