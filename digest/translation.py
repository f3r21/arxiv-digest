"""In-process EN->ES translation module for digest.

Replaces the separate translator microservice with:
- TranslationProvider seam (MyMemoryProvider in prod, NoopProvider / fakes in tests)
- Persistent SQLite WAL cache that never stores fallback/failed translations
- Global monotonic deadline across a digest run
"""

import hashlib
import logging
import os
import re
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, Self

import requests

logger = logging.getLogger("digest")

MYMEMORY_URL = "https://api.mymemory.translated.net/get"
MAX_CHUNK_CHARS = 450
SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen=True)
class TranslationConfig:
    """Translation settings loaded from environment."""

    enabled: bool
    provider: str
    mymemory_email: str
    cache_db_path: Path
    request_timeout_s: float = 10.0
    deadline_s: float = 180.0

    @classmethod
    def from_env(cls, data_dir: Path) -> Self:
        provider = os.environ.get("TRANSLATOR_PROVIDER", "none").strip().lower()
        enabled_raw = os.environ.get("TRANSLATOR_ENABLED", "").strip()
        if enabled_raw in ("0", "false", "no"):
            enabled = False
        elif enabled_raw in ("1", "true", "yes"):
            enabled = provider != "none"
        else:
            enabled = provider != "none"
        return cls(
            enabled=enabled,
            provider=provider,
            mymemory_email=os.environ.get("MYMEMORY_EMAIL", "").strip(),
            cache_db_path=data_dir / "translation_cache.db",
            request_timeout_s=float(os.environ.get("TRANSLATION_TIMEOUT_S", "10.0")),
            deadline_s=float(os.environ.get("TRANSLATION_DEADLINE_S", "180.0")),
        )


class TranslationProvider(Protocol):
    """External translation backend. Returns None on failure."""

    def translate(
        self, text: str, source: str = "en", target: str = "es"
    ) -> str | None: ...


class NoopProvider:
    """Disabled/no-op provider that always falls back to original text."""

    def translate(self, text: str, source: str = "en", target: str = "es") -> str | None:
        return None


def _split_for_translation(text: str, max_chars: int = MAX_CHUNK_CHARS) -> list[str]:
    """Split text on sentence boundaries to respect MyMemory's chunk limit."""
    if len(text) <= max_chars:
        return [text]
    sentences = SENTENCE_SPLIT.split(text)
    chunks: list[str] = []
    current = ""
    for sentence in sentences:
        if not sentence:
            continue
        candidate = f"{current} {sentence}".strip() if current else sentence
        if len(candidate) <= max_chars:
            current = candidate
            continue
        if current:
            chunks.append(current)
        if len(sentence) <= max_chars:
            current = sentence
        else:
            for i in range(0, len(sentence), max_chars):
                chunks.append(sentence[i : i + max_chars])
            current = ""
    if current:
        chunks.append(current)
    return chunks


class MyMemoryProvider:
    """MyMemory HTTP translation adapter using requests.Session."""

    def __init__(
        self,
        *,
        email: str = "",
        timeout_s: float = 10.0,
        url: str = MYMEMORY_URL,
        session: requests.Session | None = None,
    ) -> None:
        self._email = email.strip()
        self._timeout_s = timeout_s
        self._url = url
        self._session = session or requests.Session()

    def _translate_chunk(self, chunk: str, source: str, target: str) -> str | None:
        params = {"q": chunk, "langpair": f"{source}|{target}"}
        if self._email:
            params["de"] = self._email
        try:
            resp = self._session.get(
                self._url, params=params, timeout=self._timeout_s
            )
            resp.raise_for_status()
            payload = resp.json()
        except (requests.RequestException, ValueError) as exc:
            logger.warning("PROFILE: MyMemory request fallo: %s", exc)
            return None
        if payload.get("responseStatus") != 200:
            logger.warning(
                "PROFILE: MyMemory respondio status=%s details=%s",
                payload.get("responseStatus"),
                payload.get("responseDetails"),
            )
            return None
        translated = (
            payload.get("responseData", {}).get("translatedText", "") or ""
        ).strip()
        return translated or None

    def translate(self, text: str, source: str = "en", target: str = "es") -> str | None:
        if not text:
            return text
        chunks = _split_for_translation(text)
        out: list[str] = []
        for chunk in chunks:
            part = self._translate_chunk(chunk, source, target)
            if part is None:
                return None
            out.append(part)
        return " ".join(out)


class TranslationCache:
    """Persistent SQLite WAL cache for successful translations only."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._initialized = False

    def _connect(self) -> sqlite3.Connection:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(self._db_path, timeout=10.0)
        c.execute("PRAGMA journal_mode=WAL")
        if not self._initialized:
            c.execute(
                """
                CREATE TABLE IF NOT EXISTS translations (
                    cache_key  TEXT PRIMARY KEY,
                    translated TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            self._initialized = True
        return c

    @staticmethod
    def make_key(text: str, source: str, target: str) -> str:
        raw = f"{source}|{target}|{text}".encode()
        return hashlib.sha256(raw).hexdigest()

    def get(self, text: str, source: str = "en", target: str = "es") -> str | None:
        key = self.make_key(text, source, target)
        with self._connect() as c:
            row = c.execute(
                "SELECT translated FROM translations WHERE cache_key = ?", (key,)
            ).fetchone()
        return str(row[0]) if row else None

    def put(
        self, text: str, source: str, target: str, translated: str
    ) -> None:
        cleaned = (translated or "").strip()
        if not cleaned:
            return
        key = self.make_key(text, source, target)
        with self._connect() as c:
            c.execute(
                "INSERT OR REPLACE INTO translations (cache_key, translated) "
                "VALUES (?, ?)",
                (key, cleaned),
            )


class TranslationService:
    """Translates papers with in-run + SQLite caching and a global deadline."""

    def __init__(
        self,
        *,
        provider: TranslationProvider,
        cache: TranslationCache,
        deadline_s: float = 180.0,
        clock: Any = time.monotonic,
    ) -> None:
        self._provider = provider
        self._cache = cache
        self._deadline_s = deadline_s
        self._clock = clock
        self._run_cache: dict[str, str] = {}

    def translate_text(
        self,
        text: str,
        source: str = "en",
        target: str = "es",
        *,
        deadline_mono: float | None = None,
    ) -> str:
        if not text:
            return text
        key = TranslationCache.make_key(text, source, target)
        if key in self._run_cache:
            return self._run_cache[key]

        cached = self._cache.get(text, source, target)
        if cached:
            self._run_cache[key] = cached
            return cached

        if deadline_mono is not None and self._clock() >= deadline_mono:
            return text

        try:
            translated = self._provider.translate(text, source, target)
        except Exception as exc:
            logger.warning("PROFILE: translator provider error: %s", exc)
            return text

        if not translated or not translated.strip():
            # Never cache fallback/failed translations.
            return text

        cleaned = translated.strip()
        self._cache.put(text, source, target, cleaned)
        self._run_cache[key] = cleaned
        return cleaned

    def translate_papers(
        self, papers: list[dict[str, Any]], source: str = "en", target: str = "es"
    ) -> list[dict[str, Any]]:
        """Translate title and abstract (or compact summary) within global deadline."""
        deadline_mono = self._clock() + self._deadline_s
        by_key: dict[tuple[str, str, str], dict[str, Any]] = {}
        out: list[dict[str, Any]] = []

        for paper in papers:
            aid = str(paper.get("arxiv_id") or "")
            has_summary = "summary" in paper
            dedup_key = (
                (aid, "compact", str(paper["summary"]))
                if has_summary
                else (aid, "full", "")
            )
            if aid and dedup_key in by_key:
                cached_p = by_key[dedup_key]
                copy = dict(paper)
                copy["title"] = cached_p["title"]
                if has_summary:
                    copy["summary"] = cached_p["summary"]
                else:
                    copy["abstract"] = cached_p["abstract"]
                out.append(copy)
                continue

            new_paper = dict(paper)
            new_paper["title"] = self.translate_text(
                paper.get("title", ""),
                source,
                target,
                deadline_mono=deadline_mono,
            )
            if has_summary:
                new_paper["summary"] = self.translate_text(
                    str(paper.get("summary", "")),
                    source,
                    target,
                    deadline_mono=deadline_mono,
                )
            else:
                new_paper["abstract"] = self.translate_text(
                    paper.get("abstract", ""),
                    source,
                    target,
                    deadline_mono=deadline_mono,
                )
            if aid:
                by_key[dedup_key] = new_paper
            out.append(new_paper)

        logger.info(
            "PROFILE: traducidos %d papers %s->%s",
            len(out),
            source.upper(),
            target.upper(),
        )
        return out


def build_translation_service(data_dir: Path) -> TranslationService | None:
    """Factory from environment configuration. Returns None when disabled."""
    cfg = TranslationConfig.from_env(data_dir)
    if not cfg.enabled:
        return None
    if cfg.provider == "mymemory":
        provider: TranslationProvider = MyMemoryProvider(
            email=cfg.mymemory_email,
            timeout_s=cfg.request_timeout_s,
        )
    else:
        return None
    return TranslationService(
        provider=provider,
        cache=TranslationCache(cfg.cache_db_path),
        deadline_s=cfg.deadline_s,
    )
