"""Pure-stdlib extractive sentence splitter and summary builder for compact digest rows."""

import re

from filter_engine import _dedupe_keywords, _normalize

DEFAULT_SUMMARY_MAX_CHARS = 220

_CLOSING_PUNCT = frozenset(")\"'”’]")

_NEVER_SPLIT_ABBREVS = frozenset(
    {
        "fig",
        "figs",
        "eq",
        "eqs",
        "sec",
        "secs",
        "tab",
        "tabs",
        "ref",
        "refs",
        "no",
        "nos",
        "vol",
        "pp",
        "vs",
        "dr",
        "prof",
        "mr",
        "mrs",
        "ms",
        "jr",
        "sr",
        "st",
        "approx",
        "cf",
        "thm",
        "def",
        "prop",
        "cor",
        "lem",
        "alg",
        "app",
        "ch",
        "jan",
        "feb",
        "mar",
        "apr",
        "jun",
        "jul",
        "aug",
        "sep",
        "sept",
        "oct",
        "nov",
        "dec",
    }
)

_SOFT_ABBREVS = frozenset({"al", "etc"})

_LEADING_PUNCT = "(\"'“‘[-"
_MULTIPOINT_TOKEN_RE = re.compile(r"^(?:[A-Za-z]{1,3}\.)+[A-Za-z]{1,3}$")


def _is_unescaped_dollar(text: str, idx: int) -> bool:
    """Return True if text[idx] == '$' is preceded by an even number of backslashes."""
    backslashes = 0
    pos = idx - 1
    while pos >= 0 and text[pos] == "\\":
        backslashes += 1
        pos -= 1
    return backslashes % 2 == 0


def _count_unescaped_dollars(text: str) -> int:
    return sum(
        1 for i, ch in enumerate(text) if ch == "$" and _is_unescaped_dollar(text, i)
    )


def _token_before_dot(text: str, dot_idx: int) -> str:
    """Extract the non-whitespace token immediately preceding dot_idx."""
    start = dot_idx
    while start > 0 and text[start - 1] != " ":
        start -= 1
    return text[start:dot_idx].lstrip(_LEADING_PUNCT)


def _should_split_at_period(text: str, dot_idx: int, next_char: str) -> bool:
    """Apply abbreviation, initial, ordinal, and ellipsis rules at a period."""
    # Ellipsis: '...' followed by space
    if dot_idx >= 2 and text[dot_idx - 2 : dot_idx + 1] == "...":
        return next_char.isupper()

    token = _token_before_dot(text, dot_idx)
    if not token:
        return True

    # Multipoint abbreviations like e.g., i.e., w.r.t., i.i.d., a.k.a., U.S., Ph.D.
    if "." in token and _MULTIPOINT_TOKEN_RE.match(token):
        return False

    # Single-letter initials like "A. Vaswani"
    if len(token) == 1 and token.isalpha():
        return False

    # Short ordinals like "1. First" (avoid blocking 4-digit years like "2024.")
    if token.isdigit() and 1 <= len(token) <= 2:
        return False

    lowered = token.lower()
    if lowered in _NEVER_SPLIT_ABBREVS:
        return False

    if lowered in _SOFT_ABBREVS:
        return next_char.isupper()

    return True


def split_sentences(text: str) -> list[str]:
    """Split text into sentences in O(N) while preserving inline LaTeX and abbreviations."""
    cleaned = " ".join(str(text or "").split())
    if not cleaned:
        return []

    n = len(cleaned)
    use_math = _count_unescaped_dollars(cleaned) % 2 == 0
    in_math = False

    sentences: list[str] = []
    start = 0
    i = 0

    while i < n:
        ch = cleaned[i]
        if use_math and ch == "$" and _is_unescaped_dollar(cleaned, i):
            in_math = not in_math
            if i + 1 < n and cleaned[i + 1] == "$":
                i += 2
            else:
                i += 1
            continue

        if not in_math and ch in ".!?":
            end_pos = i + 1
            while end_pos < n and cleaned[end_pos] in _CLOSING_PUNCT:
                end_pos += 1

            if end_pos < n and cleaned[end_pos] == " " and end_pos + 1 < n:
                next_char = cleaned[end_pos + 1]
                should_split = True
                if ch == ".":
                    should_split = _should_split_at_period(cleaned, i, next_char)
                if should_split:
                    sentence = cleaned[start:end_pos].strip()
                    if sentence:
                        sentences.append(sentence)
                    start = end_pos + 1
                    i = end_pos + 1
                    continue

        i += 1

    tail = cleaned[start:].strip()
    if tail:
        sentences.append(tail)
    return sentences


def truncate_clean(text: str, max_chars: int = DEFAULT_SUMMARY_MAX_CHARS) -> str:
    """Truncate text cleanly at word boundary with '…', guaranteeing len <= max_chars."""
    cleaned = " ".join(str(text or "").split())
    if max_chars <= 0:
        return ""
    if len(cleaned) <= max_chars:
        return cleaned
    if max_chars == 1:
        return "…"

    limit = max_chars - 1
    cut = cleaned[:limit]
    last_space = cut.rfind(" ")
    if last_space >= limit // 2:
        cut = cut[:last_space]
    cut = cut.rstrip(" ,;:-–—(/")
    if not cut:
        cut = cleaned[:limit].rstrip()
    return f"{cut}…"


def extract_summary(
    abstract: str | None,
    keywords: list[str] | None = None,
    *,
    max_chars: int = DEFAULT_SUMMARY_MAX_CHARS,
) -> str:
    """Return the first keyword-matching sentence (or first sentence), cleanly truncated."""
    sentences = split_sentences(abstract or "")
    if not sentences:
        return ""

    compiled = _dedupe_keywords(keywords)
    chosen = sentences[0]
    if compiled:
        for sentence in sentences:
            norm_sentence = _normalize(sentence)
            if any(pattern.search(norm_sentence) for _, pattern in compiled):
                chosen = sentence
                break

    return truncate_clean(chosen, max_chars=max_chars)
