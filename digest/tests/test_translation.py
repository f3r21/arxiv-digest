"""Tests for digest/translation.py: cache persistence, failure non-caching, deadline, dedup."""

from typing import Any

import requests
from translation import (
    MyMemoryProvider,
    TranslationCache,
    TranslationService,
    _split_for_translation,
)


class _StubProvider:
    def __init__(self, responses: list[str | None] | None = None, *, raise_exc: bool = False):
        self.responses = list(responses or [])
        self.raise_exc = raise_exc
        self.calls: list[str] = []

    def translate(self, text: str, source: str = "en", target: str = "es") -> str | None:
        self.calls.append(text)
        if self.raise_exc:
            raise RuntimeError("boom")
        if self.responses:
            return self.responses.pop(0)
        return f"ES:{text}"


def test_cache_persists_across_instances_and_avoids_provider(tmp_path):
    db_path = tmp_path / "translation_cache.db"
    p1 = _StubProvider(["Titulo ES", "Resumen ES"])
    svc1 = TranslationService(provider=p1, cache=TranslationCache(db_path))

    res1 = svc1.translate_papers(
        [{"arxiv_id": "2611.00001", "title": "Title EN", "abstract": "Abstract EN"}]
    )
    assert res1[0]["title"] == "Titulo ES"
    assert res1[0]["abstract"] == "Resumen ES"
    assert len(p1.calls) == 2

    # Second instance with fresh in-run cache hits SQLite cache
    p2 = _StubProvider(["SHOULD NOT BE CALLED"])
    svc2 = TranslationService(provider=p2, cache=TranslationCache(db_path))
    res2 = svc2.translate_papers(
        [{"arxiv_id": "2611.00001", "title": "Title EN", "abstract": "Abstract EN"}]
    )
    assert res2[0]["title"] == "Titulo ES"
    assert res2[0]["abstract"] == "Resumen ES"
    assert p2.calls == []


def test_provider_failure_falls_back_to_english_and_is_not_cached(tmp_path):
    db_path = tmp_path / "translation_cache.db"
    failing = _StubProvider([None, None])
    svc1 = TranslationService(provider=failing, cache=TranslationCache(db_path))
    paper = {"arxiv_id": "2611.00001", "title": "Title EN", "abstract": "Abstract EN"}

    res1 = svc1.translate_papers([paper])
    assert res1[0]["title"] == "Title EN"
    assert res1[0]["abstract"] == "Abstract EN"
    assert paper["title"] == "Title EN"  # input not mutated

    # Next run retries provider because failure was NOT cached
    recovering = _StubProvider(["Titulo OK", "Resumen OK"])
    svc2 = TranslationService(provider=recovering, cache=TranslationCache(db_path))
    res2 = svc2.translate_papers([paper])
    assert res2[0]["title"] == "Titulo OK"
    assert res2[0]["abstract"] == "Resumen OK"
    assert len(recovering.calls) == 2


def test_provider_exception_falls_back_without_caching(tmp_path):
    db_path = tmp_path / "translation_cache.db"
    svc = TranslationService(
        provider=_StubProvider(raise_exc=True),
        cache=TranslationCache(db_path),
    )
    res = svc.translate_papers([{"arxiv_id": "1", "title": "T", "abstract": "A"}])
    assert res[0]["title"] == "T"
    assert TranslationCache(db_path).get("T", "en", "es") is None


def test_global_deadline_skips_remaining_calls_without_caching(tmp_path):
    db_path = tmp_path / "translation_cache.db"
    ticks = iter([0.0, 0.5, 5.0, 5.0])  # expires after first call
    provider = _StubProvider(["Titulo ES", "SHOULD NOT RUN"])
    svc = TranslationService(
        provider=provider,
        cache=TranslationCache(db_path),
        deadline_s=2.0,
        clock=lambda: next(ticks),
    )
    res = svc.translate_papers(
        [{"arxiv_id": "2611.00001", "title": "Title EN", "abstract": "Abstract EN"}]
    )
    assert res[0]["title"] == "Titulo ES"
    assert res[0]["abstract"] == "Abstract EN"
    assert provider.calls == ["Title EN"]
    assert TranslationCache(db_path).get("Abstract EN", "en", "es") is None


def test_deduplicates_identical_papers_within_run(tmp_path):
    provider = _StubProvider(["T1 ES", "A1 ES"])
    svc = TranslationService(
        provider=provider,
        cache=TranslationCache(tmp_path / "translation_cache.db"),
    )
    papers = [
        {"arxiv_id": "2611.00001", "title": "T1", "abstract": "A1"},
        {"arxiv_id": "2611.00001", "title": "T1", "abstract": "A1"},
    ]
    res = svc.translate_papers(papers)
    assert len(res) == 2
    assert res[0]["title"] == "T1 ES"
    assert res[1]["title"] == "T1 ES"
    assert provider.calls == ["T1", "A1"]


def test_mymemory_provider_chunking_and_error_handling():
    long_text = "First sentence here. " * 30
    chunks = _split_for_translation(long_text, max_chars=450)
    assert len(chunks) > 1
    assert all(len(c) <= 450 for c in chunks)

    class _FakeResp:
        def __init__(self, payload: dict[str, Any], status_code: int = 200) -> None:
            self._payload = payload
            self.status_code = status_code

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise requests.HTTPError(f"HTTP {self.status_code}")

        def json(self) -> dict[str, Any]:
            return self._payload

    class _FakeSession:
        def __init__(self, responses: list[_FakeResp]) -> None:
            self._responses = responses
            self.params_seen: list[dict[str, str]] = []

        def get(self, url: str, params: dict[str, str], timeout: float) -> _FakeResp:
            self.params_seen.append(params)
            return self._responses.pop(0)

    sess_ok = _FakeSession(
        [_FakeResp({"responseStatus": 200, "responseData": {"translatedText": "Hola"}})]
    )
    mm_ok = MyMemoryProvider(email="ops@example.com", session=sess_ok)  # type: ignore[arg-type]
    assert mm_ok.translate("Hello") == "Hola"
    assert sess_ok.params_seen[0]["de"] == "ops@example.com"

    sess_bad = _FakeSession(
        [_FakeResp({"responseStatus": 429, "responseDetails": "quota exceeded"})]
    )
    mm_bad = MyMemoryProvider(session=sess_bad)  # type: ignore[arg-type]
    assert mm_bad.translate("Hello") is None


def test_translate_papers_with_summary_skips_abstract_and_dedups_by_variant(tmp_path):
    provider = _StubProvider()
    svc = TranslationService(
        provider=provider,
        cache=TranslationCache(tmp_path / "translation_cache.db"),
    )
    papers = [
        {"arxiv_id": "2611.00001", "title": "T1", "abstract": "Full A1"},
        {
            "arxiv_id": "2611.00001",
            "title": "T1",
            "abstract": "Full A1",
            "summary": "Short S1",
        },
        {
            "arxiv_id": "2611.00001",
            "title": "T1",
            "abstract": "Full A1",
            "summary": "Short S2",
        },
        {
            "arxiv_id": "2611.00001",
            "title": "T1",
            "abstract": "Full A1",
            "summary": "Short S1",
        },
    ]
    res = svc.translate_papers(papers)
    assert res[0]["title"] == "ES:T1"
    assert res[0]["abstract"] == "ES:Full A1"
    assert res[1]["title"] == "ES:T1"
    assert res[1]["summary"] == "ES:Short S1"
    assert res[1]["abstract"] == "Full A1"  # preserved untranslated
    assert res[2]["summary"] == "ES:Short S2"
    assert res[3]["summary"] == "ES:Short S1"
    # Provider called for T1, Full A1, T1 (S1), Short S1, T1 (S2), Short S2.
    # 4th item is deduplicated by (aid, "compact", "Short S1").
    assert "Full A1" in provider.calls
    assert provider.calls.count("Full A1") == 1
    assert provider.calls.count("Short S1") == 1
    assert provider.calls.count("Short S2") == 1
