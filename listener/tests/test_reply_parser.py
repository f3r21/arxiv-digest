"""Parseo de numeros en replies."""

import pytest
from reply_parser import parse_issue_number, parse_reply


def test_simple_csv():
    assert parse_reply("quiero 1, 3 y 5") == [1, 3, 5]


def test_no_numbers():
    assert parse_reply("gracias por el digest") == []


def test_dedup_preserves_first_occurrence_order():
    assert parse_reply("quiero 3 luego 1 luego 3 de nuevo") == [3, 1]


def test_strips_gmail_quoted_text():
    body = """quiero el 2

On Mon, May 19, 2026 at 7:00 PM Someone wrote:
> 1   Paper viejo
> 2   Otro paper
> 5   tercer paper
"""
    assert parse_reply(body) == [2]


def test_strips_lines_starting_with_gt():
    body = """1, 4
> ignorame 9 9 9
> tambien 8
"""
    assert parse_reply(body) == [1, 4]


def test_caps_at_ten():
    body = " ".join(str(i) for i in range(1, 20))
    assert len(parse_reply(body)) == 10


def test_ignores_three_digit_numbers():
    assert parse_reply("quiero el 100 y el 5") == [5]


def test_zero_excluded():
    assert parse_reply("0 1 2") == [1, 2]


@pytest.mark.parametrize("body, expected", [
    ("El 1 y el 3", [1, 3]),
    ("De hoy quiero el 2", [2]),
    ("Para mí el 4", [4]),
    ("On 1 and 2", [1, 2]),
])
def test_natural_spanish_and_english_replies_preserve_numbers(body, expected):
    assert parse_reply(body) == expected


@pytest.mark.parametrize("quoted_header", [
    "De: foo@bar.com",
    "Para: x@y.com",
    "On Mon, Jan 1, 2026, Alice <a@b.com> wrote:",
    "El lun, 10 nov 2026 a las 9:00, Alice escribió:",
])
def test_real_quoted_headers_are_still_stripped(quoted_header):
    # Header line (including dates/times like "Jan 1" or "10 nov ... 9:00") + quoted lines -> []
    assert parse_reply(f"{quoted_header}\n> 1 Paper viejo\n> 2 Otro paper") == []
    # Reply followed by blank line + header + unprefixed quoted body -> only reply numbers
    assert parse_reply(f"quiero el 3\n\n{quoted_header}\n1 Paper viejo\n2 Otro paper") == [3]


def test_header_breaks_unprefixed_same_paragraph_quote():
    assert parse_reply("Para: x@y.com\n1 Paper viejo\n2 Otro paper") == []
    assert parse_reply("On Mon, Jan 1, 2026, Alice <a@b.com> wrote:\n1 Paper viejo\n2 Otro") == []
    assert parse_reply("1 y 3\nOn Mon, Jan 1, 2026, Alice <a@b.com> wrote:\n5") == [1, 3]


@pytest.mark.parametrize(
    "subject, expected",
    [
        ("The Daily Abstract No. 7 - cs.LG", 7),
        ("Re: The Daily Abstract No. 42 - cs.LG", 42),
        ("re: the daily abstract no. 042", 42),
        ("No. 999", 999),
        ("=?utf-8?q?Re:_The_Daily_Abstract_No._41_-_cs.LG?=", 41),
        ("Re: The Daily Abstract\r\n No. 41 - cs.LG", 41),
        ("No. 0", None),
        ("No. 000", None),
        ("", None),
        (None, None),
        ("Digest without issue number", None),
        ("Techno. 5", None),
        ("2No. 5", None),
        ("No. 1234567890", None),
    ],
)
def test_parse_issue_number(subject, expected):
    assert parse_issue_number(subject) == expected
