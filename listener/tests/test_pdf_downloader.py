"""Tests for listener.pdf_downloader: license allowlist, SSRF guards, streaming caps, and budget."""

from typing import Any

import pytest
import requests
from pdf_downloader import (
    MAX_PDF_BYTES,
    MAX_REDIRECTS,
    AttachmentBudget,
    PdfDownloader,
    classify_license,
    safe_pdf_filename,
)


class _FakeResponse:
    def __init__(
        self,
        *,
        status_code: int = 200,
        headers: dict[str, str] | None = None,
        chunks: list[bytes] | None = None,
        on_chunk: Any = None,
    ) -> None:
        self.status_code = status_code
        self.headers = headers or {}
        self._chunks = chunks or []
        self._on_chunk = on_chunk
        self.closed = False

    def iter_content(self, chunk_size: int = 65536):
        for chunk in self._chunks:
            if self._on_chunk is not None:
                self._on_chunk()
            yield chunk

    def close(self) -> None:
        self.closed = True


class _FakeSession:
    def __init__(self, handler: Any) -> None:
        self._handler = handler
        self.calls: list[dict[str, Any]] = []
        self.closed = False

    def get(self, url: str, **kwargs: Any) -> _FakeResponse:
        self.calls.append({"url": url, **kwargs})
        return self._handler(url, kwargs)

    def close(self) -> None:
        self.closed = True


@pytest.mark.parametrize(
    ("raw_uri", "expected_label", "expected_canonical", "expected_family"),
    [
        (
            "http://creativecommons.org/licenses/by/4.0/",
            "CC BY 4.0",
            "https://creativecommons.org/licenses/by/4.0/",
            "cc",
        ),
        (
            "https://www.creativecommons.org/licenses/by-nc-sa/3.0",
            "CC BY-NC-SA 3.0",
            "https://creativecommons.org/licenses/by-nc-sa/3.0/",
            "cc",
        ),
        (
            "http://creativecommons.org/licenses/by-nd/4.0/",
            "CC BY-ND 4.0",
            "https://creativecommons.org/licenses/by-nd/4.0/",
            "cc",
        ),
        (
            "https://creativecommons.org/licenses/by-nc-nd/4.0/",
            "CC BY-NC-ND 4.0",
            "https://creativecommons.org/licenses/by-nc-nd/4.0/",
            "cc",
        ),
        (
            "http://creativecommons.org/publicdomain/zero/1.0/",
            "CC0 1.0",
            "https://creativecommons.org/publicdomain/zero/1.0/",
            "cc0",
        ),
    ],
)
def test_classify_license_accepts_allowlisted_cc_and_cc0(
    raw_uri, expected_label, expected_canonical, expected_family
):
    info = classify_license(raw_uri)
    assert info.attachable is True
    assert info.label == expected_label
    assert info.canonical_uri == expected_canonical
    assert info.family == expected_family


@pytest.mark.parametrize(
    ("raw_uri", "expected_label", "expected_family"),
    [
        (None, "License not specified", "unknown"),
        ("", "License not specified", "unknown"),
        ("   ", "License not specified", "unknown"),
        (
            "http://arxiv.org/licenses/nonexclusive-distrib/1.0/",
            "arXiv non-exclusive license",
            "nonexclusive",
        ),
        (
            "https://www.arxiv.org/licenses/nonexclusive-distrib/1.0",
            "arXiv non-exclusive license",
            "nonexclusive",
        ),
        (
            "https://creativecommons.org/publicdomain/mark/1.0/",
            "See arXiv for license",
            "unknown",
        ),
        (
            "https://creativecommons.org/licenses/by/2.0/",
            "See arXiv for license",
            "unknown",
        ),
        (
            "https://creativecommons.org/licenses/by/4.0/?evil=1",
            "See arXiv for license",
            "unknown",
        ),
        (
            "https://creativecommons.org/licenses/by/4.0/#frag",
            "See arXiv for license",
            "unknown",
        ),
        (
            "https://creativecommons.org:8080/licenses/by/4.0/",
            "See arXiv for license",
            "unknown",
        ),
        (
            "https://user@creativecommons.org/licenses/by/4.0/",
            "See arXiv for license",
            "unknown",
        ),
        (
            "javascript:alert(1)",
            "See arXiv for license",
            "unknown",
        ),
        (
            "https://evil.example/licenses/by/4.0/",
            "See arXiv for license",
            "unknown",
        ),
    ],
)
def test_classify_license_rejects_non_attachable_and_malformed_uris(
    raw_uri, expected_label, expected_family
):
    info = classify_license(raw_uri)
    assert info.attachable is False
    assert info.label == expected_label
    assert info.canonical_uri is None
    assert info.family == expected_family


def test_safe_pdf_filename():
    assert safe_pdf_filename("2411.00001") == "2411.00001.pdf"
    assert safe_pdf_filename("hep-th/9901001v2") == "hep-th_9901001v2.pdf"


def test_attachment_budget():
    budget = AttachmentBudget(max_bytes=100)
    assert budget.remaining_bytes == 100
    budget.consume(40)
    assert budget.remaining_bytes == 60
    with pytest.raises(ValueError):
        budget.consume(61)
    with pytest.raises(ValueError):
        budget.consume(-1)


def test_fetch_happy_path_and_user_agent():
    pdf_bytes = b"%PDF-1.5\nhello world"
    resp = _FakeResponse(
        status_code=200,
        headers={
            "Content-Type": "application/pdf; charset=binary",
            "Content-Length": str(len(pdf_bytes)),
        },
        chunks=[pdf_bytes[:4], pdf_bytes[4:]],
    )
    session = _FakeSession(lambda url, kw: resp)
    budget = AttachmentBudget()
    dl = PdfDownloader(session=session)
    res = dl.fetch("2411.00001", budget)

    assert res.ok is True
    assert res.filename == "2411.00001.pdf"
    assert res.data == pdf_bytes
    assert res.reason is None
    assert resp.closed is True
    assert budget.remaining_bytes == 20 * 1024 * 1024 - len(pdf_bytes)
    assert session.calls[0]["url"] == "https://arxiv.org/pdf/2411.00001"
    assert session.calls[0]["allow_redirects"] is False
    assert session.calls[0]["stream"] is True
    assert "arxiv-digest/1.0" in session.calls[0]["headers"]["User-Agent"]


@pytest.mark.parametrize("bad_id", ["", "../secret", "2411.00001?a=1", "http://evil.com/1"])
def test_fetch_rejects_invalid_arxiv_id(bad_id):
    session = _FakeSession(lambda url, kw: _FakeResponse())
    dl = PdfDownloader(session=session)
    res = dl.fetch(bad_id, AttachmentBudget())
    assert res.ok is False
    assert res.reason == "invalid_id"
    assert session.calls == []


def test_fetch_allows_arxiv_redirect_and_blocks_ssrf():
    pdf_bytes = b"%PDF-1.4\nok"
    r1 = _FakeResponse(
        status_code=302,
        headers={"Location": "https://export.arxiv.org/pdf/2411.00001v1"},
    )
    r2 = _FakeResponse(
        status_code=200,
        headers={"Content-Type": "application/pdf"},
        chunks=[pdf_bytes],
    )
    responses = iter([r1, r2])
    session = _FakeSession(lambda url, kw: next(responses))
    res = PdfDownloader(session=session).fetch("2411.00001", AttachmentBudget())
    assert res.ok is True
    assert r1.closed is True
    assert r2.closed is True

    for unsafe_loc in [
        "https://evil.example/payload.pdf",
        "http://arxiv.org/pdf/2411.00001",
        "https://arxiv.org:8443/pdf/2411.00001",
        "https://user@arxiv.org/pdf/2411.00001",
    ]:
        r_bad = _FakeResponse(status_code=302, headers={"Location": unsafe_loc})
        s_bad = _FakeSession(lambda url, kw, r=r_bad: r)
        res_bad = PdfDownloader(session=s_bad).fetch("2411.00001", AttachmentBudget())
        assert res_bad.ok is False
        assert res_bad.reason == "redirect_blocked"
        assert r_bad.closed is True


def test_fetch_blocks_too_many_redirects():
    r = _FakeResponse(status_code=302, headers={"Location": "/pdf/2411.00001"})
    session = _FakeSession(lambda url, kw: r)
    res = PdfDownloader(session=session).fetch("2411.00001", AttachmentBudget())
    assert res.ok is False
    assert res.reason == "redirect_blocked"
    assert len(session.calls) == MAX_REDIRECTS + 1


def test_fetch_enforces_size_and_budget_limits():
    # Content-Length pre-check > MAX_PDF_BYTES
    r_cl = _FakeResponse(
        status_code=200,
        headers={
            "Content-Type": "application/pdf",
            "Content-Length": str(MAX_PDF_BYTES + 1),
        },
    )
    budget = AttachmentBudget()
    res = PdfDownloader(session=_FakeSession(lambda u, k: r_cl)).fetch("2411.00001", budget)
    assert res.ok is False
    assert res.reason == "too_large"
    assert budget.remaining_bytes == 20 * 1024 * 1024

    # Streaming without Content-Length exceeding remaining budget
    small_budget = AttachmentBudget(max_bytes=10)
    r_stream = _FakeResponse(
        status_code=200,
        headers={"Content-Type": "application/pdf", "Content-Length": "invalid"},
        chunks=[b"%PDF-1.5", b"123456"],
    )
    res2 = PdfDownloader(session=_FakeSession(lambda u, k: r_stream)).fetch(
        "2411.00001", small_budget
    )
    assert res2.ok is False
    assert res2.reason == "over_budget"
    assert small_budget.remaining_bytes == 10


def test_fetch_rejects_bad_content_type_magic_and_http_status():
    r_http = _FakeResponse(status_code=404, headers={"Content-Type": "application/pdf"})
    assert (
        PdfDownloader(session=_FakeSession(lambda u, k: r_http))
        .fetch("2411.00001", AttachmentBudget())
        .reason
        == "http_error"
    )

    r_ct = _FakeResponse(status_code=200, headers={"Content-Type": "text/html"})
    assert (
        PdfDownloader(session=_FakeSession(lambda u, k: r_ct))
        .fetch("2411.00001", AttachmentBudget())
        .reason
        == "invalid_content_type"
    )

    r_magic = _FakeResponse(
        status_code=200,
        headers={"Content-Type": "application/pdf"},
        chunks=[b"<html>not a pdf</html>"],
    )
    assert (
        PdfDownloader(session=_FakeSession(lambda u, k: r_magic))
        .fetch("2411.00001", AttachmentBudget())
        .reason
        == "invalid_magic"
    )


def test_fetch_handles_timeouts_and_network_errors_without_raising():
    now = [0.0]

    def clock() -> float:
        return now[0]

    def advance() -> None:
        now[0] += 2.0

    r_slow = _FakeResponse(
        status_code=200,
        headers={"Content-Type": "application/pdf"},
        chunks=[b"%PDF-", b"chunk1", b"chunk2"],
        on_chunk=advance,
    )
    res = PdfDownloader(
        session=_FakeSession(lambda u, k: r_slow),
        deadline_s=3.0,
        clock=clock,
    ).fetch("2411.00001", AttachmentBudget())
    assert res.ok is False
    assert res.reason == "timeout"

    def raise_conn(url, kw):
        raise requests.ConnectionError("reset")

    res_net = PdfDownloader(session=_FakeSession(raise_conn)).fetch(
        "2411.00001", AttachmentBudget()
    )
    assert res_net.ok is False
    assert res_net.reason == "network_error"


def test_partial_budget_skips_oversized_and_continues_with_smaller_paper():
    budget = AttachmentBudget(max_bytes=20)
    r1 = _FakeResponse(
        status_code=200,
        headers={"Content-Type": "application/pdf"},
        chunks=[b"%PDF-1234567890"],  # 15 bytes
    )
    r2 = _FakeResponse(
        status_code=200,
        headers={"Content-Type": "application/pdf", "Content-Length": "8"},
        chunks=[b"%PDF-123"],  # 8 bytes > 5 remaining
    )
    r3 = _FakeResponse(
        status_code=200,
        headers={"Content-Type": "application/pdf"},
        chunks=[b"%PDF-"],  # 5 bytes == 5 remaining
    )
    responses = iter([r1, r2, r3])
    dl = PdfDownloader(session=_FakeSession(lambda u, k: next(responses)))

    assert dl.fetch("2411.00001", budget).ok is True
    res2 = dl.fetch("2411.00002", budget)
    assert res2.ok is False
    assert res2.reason == "over_budget"
    assert dl.fetch("2411.00003", budget).ok is True
    assert budget.remaining_bytes == 0
