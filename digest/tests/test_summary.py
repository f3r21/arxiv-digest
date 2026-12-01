"""Tests for digest/summary.py: sentence splitting, clean truncation, and extraction."""

from summary import DEFAULT_SUMMARY_MAX_CHARS, extract_summary, split_sentences, truncate_clean


def test_split_sentences_empty_and_whitespace():
    assert split_sentences("") == []
    assert split_sentences("   \n\t  ") == []


def test_split_sentences_basic_punctuation_and_closings():
    text = 'First sentence! Is this second? "Yes," she said. (Fourth.) Fifth.'
    assert split_sentences(text) == [
        "First sentence!",
        "Is this second?",
        '"Yes," she said.',
        "(Fourth.)",
        "Fifth.",
    ]


def test_split_sentences_preserves_decimals_versions_initials_and_ordinals():
    text = (
        "A. Vaswani et al. (2017) proposed v2.1 with 3.5x speedup. "
        "1. First item. 2. Second item in 2024. Next sentence."
    )
    assert split_sentences(text) == [
        "A. Vaswani et al. (2017) proposed v2.1 with 3.5x speedup.",
        "1. First item.",
        "2. Second item in 2024.",
        "Next sentence.",
    ]


def test_split_sentences_preserves_multipoint_and_never_split_abbrevs():
    text = (
        "We test methods, e.g. Paxos and Raft, w.r.t. latency (i.e. p99) in the U.S. "
        "See Fig. 1 and Eq. 2 in Sec. III. Dr. Smith et al. confirm approx. 10x gains. "
        "Finally, we conclude."
    )
    assert split_sentences(text) == [
        "We test methods, e.g. Paxos and Raft, w.r.t. latency (i.e. p99) in the U.S. "
        "See Fig. 1 and Eq. 2 in Sec. III.",
        "Dr. Smith et al. confirm approx. 10x gains.",
        "Finally, we conclude.",
    ]


def test_split_sentences_soft_abbrevs_and_ellipsis():
    assert split_sentences("We study transformers, etc. for vision. Next.") == [
        "We study transformers, etc. for vision.",
        "Next.",
    ]
    assert split_sentences("We study transformers, etc. Next sentence.") == [
        "We study transformers, etc.",
        "Next sentence.",
    ]
    assert split_sentences("Wait... what happened? Wait... Next!") == [
        "Wait... what happened?",
        "Wait...",
        "Next!",
    ]


def test_split_sentences_inline_and_display_latex_and_odd_dollars():
    # Even unescaped $ -> never split inside math
    latex_text = "Consider $x_1. x_2 = 0$ and $$y. Z$$ here. Done."
    assert split_sentences(latex_text) == [
        "Consider $x_1. x_2 = 0$ and $$y. Z$$ here.",
        "Done.",
    ]

    # Escaped \$ does not toggle math mode
    escaped_text = r"It costs \$5. Next sentence."
    assert split_sentences(escaped_text) == [r"It costs \$5.", "Next sentence."]

    # Odd unescaped $ -> disable math toggle so normal splitting still works
    odd_text = "Broken $math here. Second sentence."
    assert split_sentences(odd_text) == ["Broken $math here.", "Second sentence."]


def test_truncate_clean_invariants():
    assert truncate_clean("hello", max_chars=0) == ""
    assert truncate_clean("hello", max_chars=-5) == ""
    assert truncate_clean("hello", max_chars=1) == "…"
    assert truncate_clean("short text", max_chars=50) == "short text"

    out = truncate_clean("Alpha beta gamma, delta epsilon zeta", max_chars=19)
    assert len(out) <= 19
    assert out == "Alpha beta gamma…"

    # Long single token without spaces falls back to hard cut
    hard = truncate_clean("abcdefghijklmnopqrstuvwxyz", max_chars=10)
    assert len(hard) == 10
    assert hard == "abcdefghi…"


def test_extract_summary_keyword_priority_and_fallback():
    abstract = (
        "We introduce a new benchmark for vision models. "
        "Our sparse attention mechanism reduces memory by 40%. "
        "Experiments validate the approach."
    )
    assert (
        extract_summary(abstract, keywords=["sparse attention"])
        == "Our sparse attention mechanism reduces memory by 40%."
    )
    assert (
        extract_summary(abstract, keywords=["unrelated"])
        == "We introduce a new benchmark for vision models."
    )
    assert (
        extract_summary(abstract, keywords=None)
        == "We introduce a new benchmark for vision models."
    )
    assert extract_summary(None) == ""
    assert extract_summary("   ") == ""

    long_sentence = "Word " * 100
    summary = extract_summary(long_sentence)
    assert len(summary) <= DEFAULT_SUMMARY_MAX_CHARS
    assert summary.endswith("…")
