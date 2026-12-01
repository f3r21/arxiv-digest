"""Tests for digest/arxiv_client.py using RSS, empty, and Atom XML fixtures."""

from pathlib import Path

import arxiv_client
import pytest
import requests
from arxiv_client import (
    ArxivFetchError,
    fetch_papers,
    fetch_rss_papers,
    normalize_arxiv_id,
    parse_atom,
    parse_rss,
    pdf_url_for,
)

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def _fixture(name: str) -> str:
    return (FIXTURES_DIR / name).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("oai:arXiv.org:2611.12345v1", "2611.12345"),
        ("oai:arXiv.org:hep-th/9901001v2", "hep-th/9901001"),
        ("https://arxiv.org/abs/math/0601234v2", "math/0601234"),
        ("https://arxiv.org/pdf/2611.00001v3.pdf", "2611.00001"),
        ("arXiv:2611.99999v1", "2611.99999"),
        ("  2611.00002  ", "2611.00002"),
    ],
)
def test_normalize_arxiv_id(raw: str, expected: str) -> None:
    assert normalize_arxiv_id(raw) == expected


def test_pdf_url_for_always_uses_https() -> None:
    assert pdf_url_for("2611.12345") == "https://arxiv.org/pdf/2611.12345"
    assert pdf_url_for("hep-th/9901001") == "https://arxiv.org/pdf/hep-th/9901001"


def test_parse_rss_keeps_new_and_cross_extracts_license_and_announce_date() -> None:
    res = parse_rss(_fixture("rss_cs_ai.xml"))

    assert res.announce_date == "2026-11-30"
    assert [p["arxiv_id"] for p in res.papers] == [
        "2611.12345",
        "2611.22222",
        "hep-th/9901001",
    ]

    first = res.papers[0]
    assert first["title"] == "Scaling Sparse Reasoning"
    assert first["abstract"] == "We study sparse reasoning at scale."
    assert first["authors"] == ["Alice Smith", "Bob Jones"]
    assert first["categories"] == ["cs.AI", "cs.LG"]
    assert first["license"] == "http://creativecommons.org/licenses/by/4.0/"
    assert first["pdf_url"] == "https://arxiv.org/pdf/2611.12345"
    assert first["announce_type"] == "new"

    second = res.papers[1]
    assert second["announce_type"] == "cross"
    assert second["license"] == "http://arxiv.org/licenses/nonexclusive-distrib/1.0/"

    old_style = res.papers[2]
    assert old_style["arxiv_id"] == "hep-th/9901001"
    assert old_style["license"] == ""
    assert old_style["pdf_url"] == "https://arxiv.org/pdf/hep-th/9901001"


def test_parse_rss_empty_feed_returns_empty_without_error() -> None:
    res = parse_rss(_fixture("rss_empty.xml"))
    assert res.papers == []
    assert res.announce_date == "2026-11-28"


def test_parse_atom_legacy_fixture_normalizes_old_id_and_https_fallback() -> None:
    papers = parse_atom(_fixture("atom_legacy.xml"))
    assert [p["arxiv_id"] for p in papers] == ["math/0601234", "2611.55555"]
    assert papers[0]["title"] == "Old Style Atom Paper"
    assert papers[0]["abstract"] == "Atom summary normalized."
    assert papers[0]["pdf_url"] == "https://arxiv.org/pdf/math/0601234"
    assert papers[1]["pdf_url"] == "https://arxiv.org/pdf/2611.55555v1"


class _FakeResp:
    def __init__(
        self,
        status_code: int = 200,
        text: str = "",
        headers: dict[str, str] | None = None,
    ) -> None:
        self.status_code = status_code
        self.text = text
        self.headers = headers or {}


class _FakeSession:
    def __init__(self, routes: dict[str, list[_FakeResp | BaseException]]) -> None:
        self._routes = {k: list(v) for k, v in routes.items()}
        self.calls: list[str] = []

    def get(self, url: str, headers=None, timeout=None) -> _FakeResp:
        self.calls.append(url)
        nxt = self._routes[url].pop(0)
        if isinstance(nxt, BaseException):
            raise nxt
        return nxt

    def close(self) -> None:
        pass


def test_fetch_rss_papers_sleeps_between_categories_and_deduplicates(monkeypatch) -> None:
    monkeypatch.setattr(arxiv_client, "ARXIV_RSS_BASE", "https://rss.test/rss")
    rss_ai = _fixture("rss_cs_ai.xml")
    rss_lg = rss_ai.replace("cs.AI updates", "cs.LG updates")
    sess = _FakeSession({
        "https://rss.test/rss/cs.AI": [_FakeResp(200, rss_ai)],
        "https://rss.test/rss/cs.LG": [_FakeResp(200, rss_lg)],
        "https://rss.test/rss/cs.CL": [_FakeResp(200, _fixture("rss_empty.xml"))],
    })
    sleeps: list[float] = []

    res = fetch_rss_papers(
        ["cs.AI", "cs.LG", "cs.CL"],
        session=sess,  # type: ignore[arg-type]
        inter_request_delay_s=3.0,
        sleep=sleeps.append,
    )

    assert len(sess.calls) == 3
    assert sleeps == [3.0, 3.0]
    assert [p["arxiv_id"] for p in res.papers] == [
        "2611.12345",
        "2611.22222",
        "hep-th/9901001",
    ]
    assert res.announce_date == "2026-11-30"


def test_fetch_rss_papers_honors_retry_after_and_retries_transient_errors(monkeypatch) -> None:
    monkeypatch.setattr(arxiv_client, "ARXIV_RSS_BASE", "https://rss.test/rss")
    sess = _FakeSession({
        "https://rss.test/rss/cs.AI": [
            _FakeResp(429, "", headers={"Retry-After": "42"}),
            requests.ReadTimeout("slow"),
            _FakeResp(200, "<html>not xml"),
            _FakeResp(200, _fixture("rss_cs_ai.xml")),
        ],
    })
    sleeps: list[float] = []

    res = fetch_rss_papers(
        ["cs.AI"],
        session=sess,  # type: ignore[arg-type]
        inter_request_delay_s=0.0,
        retry_delays=(15.0, 30.0, 60.0),
        sleep=sleeps.append,
    )

    assert len(res.papers) == 3
    assert sleeps == [42.0, 30.0, 60.0]


def test_fetch_rss_papers_raises_immediately_on_404_and_after_exhausted_retries(
    monkeypatch,
) -> None:
    monkeypatch.setattr(arxiv_client, "ARXIV_RSS_BASE", "https://rss.test/rss")
    sess_404 = _FakeSession({"https://rss.test/rss/bad.CAT": [_FakeResp(404, "not found")]})
    sleeps: list[float] = []
    with pytest.raises(ArxivFetchError, match="404"):
        fetch_rss_papers(
            ["bad.CAT"],
            session=sess_404,  # type: ignore[arg-type]
            sleep=sleeps.append,
        )
    assert sleeps == []

    sess_503 = _FakeSession({
        "https://rss.test/rss/cs.AI": [_FakeResp(503, "down")] * 3,
    })
    with pytest.raises(ArxivFetchError, match="503"):
        fetch_rss_papers(
            ["cs.AI"],
            session=sess_503,  # type: ignore[arg-type]
            retry_delays=(5.0, 10.0),
            sleep=sleeps.append,
        )
    assert sleeps == [5.0, 10.0]


def test_fetch_papers_requires_categories() -> None:
    with pytest.raises(ValueError, match="al menos una categoria"):
        fetch_papers([])


def test_user_agent_has_no_hardcoded_personal_email() -> None:
    assert "99bigdatacloud" not in arxiv_client.USER_AGENT
