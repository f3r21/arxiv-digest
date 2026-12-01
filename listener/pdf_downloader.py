"""License classification and bounded PDF downloading for reply attachments.

Isolated from digest/ per ADR 0001. Enforces strict Creative Commons / CC0
allowlisting, SSRF-safe arXiv-only redirects, streaming memory caps (10 MiB per
PDF, 20 MiB per email), and wall-clock deadlines.
"""

from __future__ import annotations

import logging
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

import requests

logger = logging.getLogger("listener")

MAX_PDF_BYTES = 10 * 1024 * 1024  # 10 MiB
MAX_TOTAL_ATTACHMENT_BYTES = 20 * 1024 * 1024  # 20 MiB
CONNECT_TIMEOUT_S = 5.0
READ_TIMEOUT_S = 15.0
PDF_DEADLINE_S = 30.0
MAX_REDIRECTS = 3
CHUNK_SIZE = 65536
ALLOWED_PDF_HOSTS = frozenset({"arxiv.org", "export.arxiv.org"})
ARXIV_ID_RE = re.compile(
    r"^(?:\d{4}\.\d{4,5}|[a-z-]+(?:\.[A-Za-z]{2})?/\d{7})(?:v\d+)?$"
)

_CC_HOST_ALLOWLIST = frozenset({"creativecommons.org", "www.creativecommons.org"})
_ARXIV_HOST_ALLOWLIST = frozenset({"arxiv.org", "www.arxiv.org"})
_CC_LICENSE_RE = re.compile(
    r"^/licenses/(by|by-sa|by-nc|by-nc-sa|by-nd|by-nc-nd)/(3\.0|4\.0)$"
)
_CC0_RE = re.compile(r"^/publicdomain/zero/1\.0$")
_PDF_MAGIC = b"%PDF-"
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})


def _build_user_agent() -> str:
    base = "arxiv-digest/1.0 (+https://arxivdaily.ignorelist.com"
    contact = os.environ.get("ARXIV_CONTACT_EMAIL", "").strip()
    if contact:
        return f"{base}; mailto:{contact})"
    return f"{base})"


USER_AGENT = _build_user_agent()


@dataclass(frozen=True)
class LicenseInfo:
    """Normalized license classification for a paper."""

    attachable: bool
    label: str
    canonical_uri: str | None
    family: str


def _unknown_license() -> LicenseInfo:
    return LicenseInfo(
        attachable=False,
        label="See arXiv for license",
        canonical_uri=None,
        family="unknown",
    )


def classify_license(raw_uri: str | None) -> LicenseInfo:
    """Classify a dc:rights license URI using a strict fail-closed allowlist.

    Reconstructs canonical HTTPS URIs for Creative Commons / CC0 licenses so
    templates never render untrusted raw URI strings.
    """
    if not raw_uri or not raw_uri.strip():
        return LicenseInfo(
            attachable=False,
            label="License not specified",
            canonical_uri=None,
            family="unknown",
        )

    parsed = urlparse(raw_uri.strip())
    try:
        port = parsed.port
    except ValueError:
        return _unknown_license()

    if (
        parsed.scheme.lower() not in {"http", "https"}
        or parsed.username is not None
        or parsed.password is not None
        or port is not None
        or parsed.query
        or parsed.fragment
        or parsed.params
    ):
        return _unknown_license()

    host = (parsed.hostname or "").lower()
    path = parsed.path.lower().rstrip("/")

    if host in _CC_HOST_ALLOWLIST:
        cc_match = _CC_LICENSE_RE.match(path)
        if cc_match:
            slug, ver = cc_match.groups()
            return LicenseInfo(
                attachable=True,
                label=f"CC {slug.upper()} {ver}",
                canonical_uri=f"https://creativecommons.org/licenses/{slug}/{ver}/",
                family="cc",
            )
        if _CC0_RE.match(path):
            return LicenseInfo(
                attachable=True,
                label="CC0 1.0",
                canonical_uri="https://creativecommons.org/publicdomain/zero/1.0/",
                family="cc0",
            )
        return _unknown_license()

    if host in _ARXIV_HOST_ALLOWLIST and path.startswith("/licenses/nonexclusive-distrib/"):
        return LicenseInfo(
            attachable=False,
            label="arXiv non-exclusive license",
            canonical_uri=None,
            family="nonexclusive",
        )

    return _unknown_license()


def safe_pdf_filename(arxiv_id: str) -> str:
    """Convert an arXiv ID (including legacy category/id) into a flat PDF filename."""
    return f"{arxiv_id.replace('/', '_')}.pdf"


class AttachmentBudget:
    """Tracks remaining attachment byte budget across a single reply email."""

    def __init__(self, max_bytes: int = MAX_TOTAL_ATTACHMENT_BYTES) -> None:
        self._remaining = max_bytes

    @property
    def remaining_bytes(self) -> int:
        return self._remaining

    def consume(self, size: int) -> None:
        if size < 0 or size > self._remaining:
            raise ValueError("insufficient attachment budget")
        self._remaining -= size


@dataclass(frozen=True)
class PdfDownloadResult:
    """Outcome of a single PDF download attempt."""

    ok: bool
    filename: str
    data: bytes | None = None
    reason: str | None = None


def _is_safe_pdf_url(url: str) -> bool:
    parsed = urlparse(url)
    try:
        port = parsed.port
    except ValueError:
        return False
    return (
        parsed.scheme.lower() == "https"
        and (parsed.hostname or "").lower() in ALLOWED_PDF_HOSTS
        and port in (None, 443)
        and parsed.username is None
        and parsed.password is None
    )


def _parse_content_length(raw: str | None) -> int | None:
    if not raw:
        return None
    try:
        val = int(raw.strip())
    except ValueError:
        return None
    return val if val >= 0 else None


class PdfDownloader:
    """Downloads arXiv PDFs via streaming with strict size, host, and time bounds."""

    def __init__(
        self,
        *,
        session: requests.Session | None = None,
        deadline_s: float = PDF_DEADLINE_S,
        clock: Callable[[], float] = time.monotonic,
        user_agent: str | None = None,
    ) -> None:
        self._owns_session = session is None
        self._session = session or requests.Session()
        self._deadline_s = deadline_s
        self._clock = clock
        self._user_agent = user_agent or _build_user_agent()

    def __enter__(self) -> PdfDownloader:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        if self._owns_session:
            self._session.close()

    def _open_final_response(
        self, start_url: str, deadline: float
    ) -> tuple[requests.Response | None, str | None]:
        current_url = start_url
        for _ in range(MAX_REDIRECTS + 1):
            if self._clock() > deadline:
                return None, "timeout"
            resp = self._session.get(
                current_url,
                allow_redirects=False,
                stream=True,
                timeout=(CONNECT_TIMEOUT_S, READ_TIMEOUT_S),
                headers={"User-Agent": self._user_agent},
            )
            if resp.status_code in _REDIRECT_STATUSES:
                location = resp.headers.get("Location")
                resp.close()
                if not location:
                    return None, "redirect_blocked"
                next_url = urljoin(current_url, location)
                if not _is_safe_pdf_url(next_url):
                    logger.warning("WARN: blocked unsafe PDF redirect to %r", next_url)
                    return None, "redirect_blocked"
                current_url = next_url
                continue
            return resp, None
        return None, "redirect_blocked"

    def _read_bounded_pdf(
        self,
        resp: requests.Response,
        filename: str,
        budget: AttachmentBudget,
        deadline: float,
    ) -> PdfDownloadResult:
        if resp.status_code != 200:
            return PdfDownloadResult(ok=False, filename=filename, reason="http_error")

        media_type = (resp.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
        if media_type != "application/pdf":
            return PdfDownloadResult(
                ok=False, filename=filename, reason="invalid_content_type"
            )

        content_length = _parse_content_length(resp.headers.get("Content-Length"))
        if content_length is not None:
            if content_length > MAX_PDF_BYTES:
                return PdfDownloadResult(ok=False, filename=filename, reason="too_large")
            if content_length > budget.remaining_bytes:
                return PdfDownloadResult(ok=False, filename=filename, reason="over_budget")

        buf = bytearray()
        for chunk in resp.iter_content(chunk_size=CHUNK_SIZE):
            if self._clock() > deadline:
                return PdfDownloadResult(ok=False, filename=filename, reason="timeout")
            if not chunk:
                continue
            buf.extend(chunk)
            if len(buf) > MAX_PDF_BYTES:
                return PdfDownloadResult(ok=False, filename=filename, reason="too_large")
            if len(buf) > budget.remaining_bytes:
                return PdfDownloadResult(ok=False, filename=filename, reason="over_budget")
            if len(buf) < len(_PDF_MAGIC):
                if not _PDF_MAGIC.startswith(bytes(buf)):
                    return PdfDownloadResult(
                        ok=False, filename=filename, reason="invalid_magic"
                    )
            elif not buf.startswith(_PDF_MAGIC):
                return PdfDownloadResult(
                    ok=False, filename=filename, reason="invalid_magic"
                )

        if self._clock() > deadline:
            return PdfDownloadResult(ok=False, filename=filename, reason="timeout")
        if len(buf) < len(_PDF_MAGIC) or not buf.startswith(_PDF_MAGIC):
            return PdfDownloadResult(ok=False, filename=filename, reason="invalid_magic")

        data = bytes(buf)
        budget.consume(len(data))
        return PdfDownloadResult(ok=True, filename=filename, data=data)

    def fetch(self, arxiv_id: str, budget: AttachmentBudget) -> PdfDownloadResult:
        """Download a single arXiv PDF within `budget` and `PDF_DEADLINE_S`. Never raises."""
        filename = safe_pdf_filename(arxiv_id)
        if not ARXIV_ID_RE.match(arxiv_id):
            return PdfDownloadResult(ok=False, filename=filename, reason="invalid_id")
        if budget.remaining_bytes <= 0:
            return PdfDownloadResult(ok=False, filename=filename, reason="over_budget")

        url = f"https://arxiv.org/pdf/{arxiv_id}"
        deadline = self._clock() + self._deadline_s
        try:
            resp, err_reason = self._open_final_response(url, deadline)
            if resp is None:
                return PdfDownloadResult(
                    ok=False, filename=filename, reason=err_reason or "network_error"
                )
            try:
                return self._read_bounded_pdf(resp, filename, budget, deadline)
            finally:
                resp.close()
        except requests.Timeout:
            return PdfDownloadResult(ok=False, filename=filename, reason="timeout")
        except requests.RequestException as exc:
            logger.warning("WARN: PDF download failed for %s: %s", arxiv_id, exc)
            return PdfDownloadResult(ok=False, filename=filename, reason="network_error")
        except Exception as exc:
            logger.warning(
                "WARN: unexpected PDF download error for %s: %s",
                arxiv_id,
                type(exc).__name__,
            )
            return PdfDownloadResult(ok=False, filename=filename, reason="network_error")
