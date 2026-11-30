"""Compliance checks: LICENSE, stale strings in templates, and arXiv acknowledgment."""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
TEMPLATE_DIRS = [
    REPO_ROOT / "digest" / "templates",
    REPO_ROOT / "listener" / "templates",
    REPO_ROOT / "subscriptions" / "templates",
]


def test_license_is_mit_with_author():
    license_path = REPO_ROOT / "LICENSE"
    assert license_path.is_file()
    content = license_path.read_text(encoding="utf-8")
    assert "MIT License" in content
    assert "Fernando Ramirez Arredondo" in content


def test_templates_have_no_stale_references():
    forbidden = ("Brevo", "reply STOP", "reply DELETE", "purged within 24")
    for tdir in TEMPLATE_DIRS:
        for path in sorted(tdir.iterdir()):
            if not path.is_file():
                continue
            text = path.read_text(encoding="utf-8")
            for term in forbidden:
                assert term.lower() not in text.lower(), f"stale {term!r} in {path}"
            if path.name != "_base.html":
                assert "{{ today_label }}" not in text, f"stale {{{{ today_label }}}} in {path}"

    base_path = REPO_ROOT / "subscriptions" / "templates" / "_base.html"
    base_text = base_path.read_text(encoding="utf-8")
    assert "Vol. I · {{ today_label }}" in base_text


def test_arxiv_interoperability_and_non_affiliation_notice_present():
    required_templates = [
        REPO_ROOT / "subscriptions" / "templates" / "_base.html",
        REPO_ROOT / "subscriptions" / "templates" / "terms.html",
        REPO_ROOT / "digest" / "templates" / "digest.html",
        REPO_ROOT / "digest" / "templates" / "digest.txt",
        REPO_ROOT / "listener" / "templates" / "reply.html",
        REPO_ROOT / "listener" / "templates" / "reply.txt",
    ]
    for path in required_templates:
        normalized = " ".join(path.read_text(encoding="utf-8").split())
        assert "Thank you to arXiv for use of its open access interoperability." in normalized, path
        assert (
            "not affiliated with, endorsed by, or sponsored by arXiv or Cornell University."
            in normalized
        ), path
