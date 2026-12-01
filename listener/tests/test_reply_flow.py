"""End-to-end reply flow through poll_once with a fake inbox and a fake SMTP server."""

import db
import main

from tests.conftest import make_paper

PAPERS = [
    make_paper("2411.00001", "Attention Is Still All You Need"),
    make_paper("2411.00002", "Sparse Mixtures of Experts"),
    make_paper("2411.00003", "Diffusion for Tabular Data"),
]


def _bodies(msg) -> tuple[str, str]:
    text = msg.get_body(preferencelist=("plain",)).get_content()
    html = msg.get_body(preferencelist=("html",)).get_content()
    return text, html


def test_reply_lists_links_and_attaches_nothing(inbox, smtp, add_subscriber):
    add_subscriber("ana@example.com", PAPERS)
    inbox.add("m1", "ana@example.com", "1 3")

    main.poll_once(inbox)

    assert len(smtp.outbox) == 1
    sent = smtp.outbox[0]
    assert sent["To"] == "ana@example.com"
    assert list(sent.iter_attachments()) == []
    text, html = _bodies(sent)
    for body in (text, html):
        assert "Attention Is Still All You Need" in body
        assert "https://arxiv.org/abs/2411.00001" in body
        assert "https://arxiv.org/pdf/2411.00001" in body
        assert "Diffusion for Tabular Data" in body
        assert "https://arxiv.org/abs/2411.00003" in body
        assert "https://arxiv.org/pdf/2411.00003" in body
        assert "2411.00002" not in body
    assert "attached" not in text.lower()
    assert db.is_processed("m1")
    assert inbox.deleted == ["m1"]


def test_reply_quotes_only_delivered_numbers(inbox, smtp, add_subscriber):
    add_subscriber("ana@example.com", PAPERS)
    inbox.add("m1", "ana@example.com", "2 9 3")

    main.poll_once(inbox)

    text, html = _bodies(smtp.outbox[0])
    for body in (text, html):
        assert "You asked for papers 2 and 3." in body
    assert "2 papers" in smtp.outbox[0]["Subject"]


def test_no_reply_when_no_number_is_in_range(inbox, smtp, add_subscriber):
    add_subscriber("ana@example.com", PAPERS)
    inbox.add("m1", "ana@example.com", "8 9")

    main.poll_once(inbox)

    assert smtp.outbox == []
    assert db.is_processed("m1")


def test_html_reply_escapes_titles_and_text_reply_keeps_them_raw(
    inbox, smtp, add_subscriber
):
    add_subscriber("ana@example.com", [make_paper("2411.00009", "Bounds for p<1 & q>2")])
    inbox.add("m1", "ana@example.com", "1")

    main.poll_once(inbox)

    text, html = _bodies(smtp.outbox[0])
    assert "Bounds for p&lt;1 &amp; q&gt;2" in html
    assert "p<1" not in html
    assert "Bounds for p<1 & q>2" in text


def test_reply_flow_attaches_cc_paper_via_main_poll_once(
    inbox, smtp, add_subscriber, monkeypatch
):
    from pdf_downloader import PdfDownloadResult

    class _FakeDownloader:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return None

        def fetch(self, arxiv_id, budget):
            data = b"%PDF-1.5\nfake"
            budget.consume(len(data))
            return PdfDownloadResult(ok=True, filename=f"{arxiv_id}.pdf", data=data)

    monkeypatch.setattr(main, "PdfDownloader", _FakeDownloader)

    cc_paper = make_paper("2411.00001", "Open Paper")
    cc_paper["license"] = "http://creativecommons.org/licenses/by/4.0/"
    non_cc_paper = make_paper("2411.00002", "Restricted Paper")
    non_cc_paper["license"] = "http://arxiv.org/licenses/nonexclusive-distrib/1.0/"

    add_subscriber("ana@example.com", [cc_paper, non_cc_paper])
    inbox.add("m1", "ana@example.com", "1 2")

    assert main.poll_once(inbox) == 0
    assert len(smtp.outbox) == 1
    sent = smtp.outbox[0]
    atts = list(sent.iter_attachments())
    assert len(atts) == 1
    assert atts[0].get_filename() == "2411.00001.pdf"
    assert atts[0].get_payload(decode=True) == b"%PDF-1.5\nfake"
    text, html = _bodies(sent)
    assert "CC BY 4.0" in html
    assert "arXiv non-exclusive license" in text


def test_stale_issue_reply_is_dropped_without_fetching_body_or_sending(
    inbox, smtp, add_subscriber
):
    add_subscriber("ana@example.com", PAPERS, issue=7)
    inbox.add("m1", "ana@example.com", "1", subject="Re: The Daily Abstract No. 6 - cs.LG")

    assert main.poll_once(inbox) == 0
    assert smtp.outbox == []
    assert inbox.fetched == []
    assert db.is_processed("m1")
    assert inbox.deleted == ["m1"]
