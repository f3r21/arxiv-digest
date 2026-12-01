"""filter_engine: pura, sin estado, se llama N veces per-subscriber."""

from filter_engine import apply_filters, rank_papers

PAPER_KUBE = {
    "arxiv_id": "1",
    "title": "Kubernetes Scheduling",
    "abstract": "Optimizing pod placement on Kubernetes clusters.",
    "authors": ["Alice Doe"],
    "categories": ["cs.DC"],
}
PAPER_TRANS = {
    "arxiv_id": "2",
    "title": "Linear Transformers",
    "abstract": "A transformer architecture with linear attention.",
    "authors": ["Bob Smith"],
    "categories": ["cs.LG"],
}
PAPER_RL = {
    "arxiv_id": "3",
    "title": "Sparse Reward RL",
    "abstract": "Reinforcement learning from sparse signals.",
    "authors": ["Carol Wu"],
    "categories": ["cs.AI"],
}


def test_keyword_match_in_title():
    out = apply_filters(
        [PAPER_KUBE, PAPER_TRANS], {"keywords": ["transformer"], "authors": []}
    )
    assert len(out) == 1
    assert out[0]["arxiv_id"] == "2"
    assert "transformer" in out[0]["match_reason"]


def test_keyword_match_in_abstract():
    out = apply_filters(
        [PAPER_KUBE], {"keywords": ["pod"], "authors": []}
    )
    assert len(out) == 1


def test_author_match():
    out = apply_filters(
        [PAPER_KUBE, PAPER_TRANS], {"keywords": [], "authors": ["Smith"]}
    )
    assert len(out) == 1
    assert out[0]["arxiv_id"] == "2"
    assert "autor:Smith" in out[0]["match_reason"]


def test_empty_filters_returns_nothing():
    out = apply_filters([PAPER_KUBE, PAPER_TRANS], {"keywords": [], "authors": []})
    assert out == []


def test_case_insensitive_keywords():
    out = apply_filters(
        [PAPER_TRANS], {"keywords": ["TRANSFORMER"], "authors": []}
    )
    assert len(out) == 1


def test_multiple_keywords_or_logic():
    out = apply_filters(
        [PAPER_KUBE, PAPER_TRANS, PAPER_RL],
        {"keywords": ["kubernetes", "reinforcement"], "authors": []},
    )
    assert {p["arxiv_id"] for p in out} == {"1", "3"}


def test_apply_filters_does_not_mutate_input_papers():
    shared = [
        dict(PAPER_KUBE, authors=list(PAPER_KUBE["authors"])),
        dict(PAPER_TRANS, authors=list(PAPER_TRANS["authors"])),
        dict(PAPER_RL, authors=list(PAPER_RL["authors"])),
    ]
    snapshot = [dict(p) for p in shared]

    matched_kw = apply_filters(shared, {"keywords": ["transformer"], "authors": []})
    matched_author = apply_filters(shared, {"keywords": [], "authors": ["Carol"]})

    assert len(matched_kw) == 1 and "match_reason" in matched_kw[0]
    assert len(matched_author) == 1 and "match_reason" in matched_author[0]
    for orig, before in zip(shared, snapshot, strict=True):
        assert "match_reason" not in orig
        assert orig == before


def test_word_boundary_avoids_substring_false_positives():
    papers = [
        {
            "arxiv_id": "1",
            "title": "Average Performance of Systems",
            "abstract": "Training models as said in prior work.",
            "authors": ["A"],
            "categories": ["cs.LG"],
        },
        {
            "arxiv_id": "2",
            "title": "RAG Pipelines for AI",
            "abstract": "Retrieval augmented generation.",
            "authors": ["B"],
            "categories": ["cs.LG"],
        },
    ]
    out = apply_filters(papers, {"keywords": ["rag", "ai"], "authors": []})
    assert [p["arxiv_id"] for p in out] == ["2"]


def test_simple_plurals_and_special_tokens():
    papers = [
        {
            "arxiv_id": "1",
            "title": "LLMs and Transformers",
            "abstract": "We also evaluate 3Ds and C++ code.",
            "authors": ["A"],
        },
        {
            "arxiv_id": "2",
            "title": "C++20 Templates",
            "abstract": "Modern C++20 features.",
            "authors": ["B"],
        },
    ]
    out_llm = apply_filters(papers, {"keywords": ["llm", "transformer"], "authors": []})
    assert [p["arxiv_id"] for p in out_llm] == ["1"]

    out_cpp = apply_filters(papers, {"keywords": ["C++"], "authors": []})
    assert [p["arxiv_id"] for p in out_cpp] == ["1"]

    out_3d = apply_filters(papers, {"keywords": ["3D"], "authors": []})
    assert [p["arxiv_id"] for p in out_3d] == ["1"]


def test_hyphenated_and_unicode_keywords():
    papers = [
        {
            "arxiv_id": "1",
            "title": "Graph-Neural Networks",
            "abstract": "Evaluating CAFÉ and GROßE models.",
            "authors": ["A"],
        }
    ]
    out = apply_filters(
        papers,
        {"keywords": ["graph neural network", "café", "ß"], "authors": []},
    )
    assert len(out) == 1
    assert "graph neural network" in out[0]["match_reason"]
    assert "café" in out[0]["match_reason"]


def test_empty_whitespace_and_duplicate_keywords_ignored():
    out = apply_filters(
        [PAPER_TRANS],
        {"keywords": ["", "   ", "--", "transformer", "TRANSFORMER"], "authors": []},
    )
    assert len(out) == 1
    assert out[0]["match_reason"] == "transformer"


def test_scoring_and_deterministic_tie_breakers():
    papers = [
        # score=3 (1 title hit), distinct_hits=1
        {
            "arxiv_id": "p-title-1",
            "title": "Alpha Study",
            "abstract": "Unrelated.",
            "authors": ["X"],
            "published": "2026-12-01T10:00:00Z",
            "announce_type": "new",
        },
        # score=3 (3 abstract hits), distinct_hits=3 -> beats p-title-1 on distinct_hits
        {
            "arxiv_id": "p-abs-3",
            "title": "Unrelated",
            "abstract": "Alpha beta gamma.",
            "authors": ["X"],
            "published": "2026-12-01T08:00:00Z",
            "announce_type": "new",
        },
        # score=4 (title +3, abstract +1) -> highest score
        {
            "arxiv_id": "p-top",
            "title": "Alpha Study",
            "abstract": "With beta.",
            "authors": ["X"],
            "published": "2026-11-30T10:00:00Z",
            "announce_type": "cross",
        },
    ]
    out = apply_filters(
        papers, {"keywords": ["alpha", "beta", "gamma"], "authors": []}
    )
    assert [p["arxiv_id"] for p in out] == ["p-top", "p-abs-3", "p-title-1"]


def test_rank_papers_recency_announce_type_and_id_without_mutation():
    papers = [
        {"arxiv_id": "b", "published": "2026-12-01T10:00:00Z", "announce_type": "cross"},
        {"arxiv_id": "a", "published": "2026-12-01T10:00:00Z", "announce_type": "new"},
        {"arxiv_id": "c", "published": "2026-12-02T10:00:00Z", "announce_type": "cross"},
        {"arxiv_id": "d", "published": "invalid-date", "announce_type": "new"},
        {"arxiv_id": "e", "announce_type": "new"},
    ]
    snapshot = [dict(p) for p in papers]
    ranked = rank_papers(papers)
    assert [p["arxiv_id"] for p in ranked] == ["c", "a", "b", "d", "e"]
    assert papers == snapshot
