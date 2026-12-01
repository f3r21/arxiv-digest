"""Cross-service JSON contract test for archive edition files written by digest."""

import json

import archive_repo


def test_subscriptions_reads_digest_archive_edition_contract(tmp_path, monkeypatch):
    monkeypatch.setattr(archive_repo, "ARCHIVE_DIR", tmp_path)
    cat_dir = tmp_path / "cs.AI"
    cat_dir.mkdir(parents=True)
    # Exact JSON shape written by digest/archive_writer.py
    (cat_dir / "2026-11-30.json").write_text(
        json.dumps(
            {
                "category": "cs.AI",
                "date": "2026-11-30",
                "issue": 12,
                "generated_at": "2026-11-30T07:00:00+00:00",
                "papers": [
                    {
                        "arxiv_id": "2611.00001",
                        "title": "Contract Paper",
                        "authors": ["A. Author"],
                        "abstract": "Abstract text.",
                        "categories": ["cs.AI"],
                        "published": "2026-11-30T00:00:00Z",
                        "pdf_url": "https://arxiv.org/pdf/2611.00001",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    ed = archive_repo.load_edition("cs.AI", "2026-11-30")
    assert ed is not None
    assert ed.category == "cs.AI"
    assert ed.date_str == "2026-11-30"
    assert ed.issue == 12
    assert ed.generated_at == "2026-11-30T07:00:00+00:00"
    assert len(ed.papers) == 1
    assert ed.papers[0]["arxiv_id"] == "2611.00001"
