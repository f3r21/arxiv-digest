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
from xml.sax.saxutils import escape as xml_escape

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


def build_sitemap_xml(base_url: str) -> str:
    """Build XML sitemap for static pages and all archived editions."""
    base = base_url.rstrip("/")
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">',
        (
            f"  <url><loc>{xml_escape(base)}/</loc>"
            "<changefreq>daily</changefreq><priority>1.0</priority></url>"
        ),
        (
            f"  <url><loc>{xml_escape(base)}/privacy</loc>"
            "<changefreq>monthly</changefreq><priority>0.3</priority></url>"
        ),
        (
            f"  <url><loc>{xml_escape(base)}/terms</loc>"
            "<changefreq>monthly</changefreq><priority>0.3</priority></url>"
        ),
        (
            f"  <url><loc>{xml_escape(base)}/archive</loc>"
            "<changefreq>daily</changefreq><priority>0.8</priority></url>"
        ),
    ]
    for category, _n in list_categories():
        lines.append(
            f"  <url><loc>{xml_escape(base)}/archive/{xml_escape(category)}</loc>"
            "<changefreq>daily</changefreq><priority>0.7</priority></url>"
        )
    for category, date_str in iter_all_editions():
        loc = xml_escape(edition_url(base, category, date_str))
        lines.append(
            f"  <url><loc>{loc}</loc>"
            "<changefreq>monthly</changefreq><priority>0.5</priority></url>"
        )
    lines.append("</urlset>")
    return "\n".join(lines) + "\n"


def build_atom_feed_xml(
    base_url: str, category: str, category_name: str, limit: int = 20
) -> str:
    """Build an RFC 4287 Atom feed for the latest editions of a category."""
    base = base_url.rstrip("/")
    dates = list_editions(category, limit=limit)
    entries: list[str] = []
    for d in dates:
        ed = load_edition(category, d)
        if ed is None:
            continue
        title = xml_escape(f"The Daily Abstract — {category} — {d}")
        permalink = xml_escape(edition_url(base, category, d))
        summary_lines = [
            f"<p>{len(ed.papers)} papers in {xml_escape(category)} for {xml_escape(d)}.</p><ol>"
        ]
        for p in ed.papers[:10]:
            t = xml_escape(str(p.get("title") or ""))
            arxiv_id = xml_escape(str(p.get("arxiv_id") or ""))
            summary_lines.append(
                f'<li>{t} — <a href="https://arxiv.org/abs/{arxiv_id}">arxiv:{arxiv_id}</a></li>'
            )
        summary_lines.append("</ol>")
        summary = "".join(summary_lines).replace("]]>", "]]&gt;")
        updated = xml_escape(ed.generated_at or f"{d}T00:00:00Z")
        entries.append(
            f"<entry>\n"
            f"  <title>{title}</title>\n"
            f'  <link href="{permalink}"/>\n'
            f"  <id>{permalink}</id>\n"
            f"  <updated>{updated}</updated>\n"
            f'  <summary type="html"><![CDATA[{summary}]]></summary>\n'
            f"</entry>"
        )
    feed_updated = xml_escape(f"{dates[0]}T00:00:00Z" if dates else "1970-01-01T00:00:00Z")
    feed_title = xml_escape(f"The Daily Abstract — {category_name} ({category})")
    cat_esc = xml_escape(category)
    self_esc = xml_escape(feed_url(base, category))
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<feed xmlns="http://www.w3.org/2005/Atom">\n'
        f"  <title>{feed_title}</title>\n"
        "  <author><name>The Daily Abstract</name></author>\n"
        f'  <link href="{xml_escape(base)}/archive/{cat_esc}"/>\n'
        f'  <link rel="self" href="{self_esc}"/>\n'
        f"  <id>{xml_escape(base)}/archive/{cat_esc}</id>\n"
        f"  <updated>{feed_updated}</updated>\n"
        f"  <subtitle>Daily archive of new arXiv papers in {cat_esc}.</subtitle>\n"
        + "\n".join(entries)
        + "\n</feed>\n"
    )
