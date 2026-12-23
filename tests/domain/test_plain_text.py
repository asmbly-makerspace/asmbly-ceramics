"""The check on free text the studio keeps: each refusal, their order and the limit.
`test_notes.py` holds the shapes' many spellings."""

import pytest

from asmbly_ceramics.domain.limits import TEST_NOTE_MAX
from asmbly_ceramics.domain.plain_text import TextRefusal, check_plain_text
from tests.domain.builders import TEST_PHONE_DIGITS, an_address

FULLWIDTH = str.maketrans("0123456789", "".join(chr(0xFF10 + n) for n in range(10)))


def refusal(text: str, limit: int = TEST_NOTE_MAX) -> TextRefusal | None:
    return check_plain_text(text, limit)[1]


@pytest.mark.parametrize("text", ["", " \r\n\t ", "\u200b\u2028"])
def test_nothing_left_after_cleaning_is_empty(text: str) -> None:
    assert check_plain_text(text, TEST_NOTE_MAX) == ("", TextRefusal.EMPTY)


@pytest.mark.parametrize("control", ["\x00", "\x1b", "\x08", "\x85"])
def test_a_control_character_is_not_plain(control: str) -> None:
    assert refusal(f"New{control}glaze") is TextRefusal.PLAIN


def test_the_limit_counts_the_cleaned_text() -> None:
    assert TEST_NOTE_MAX == 500
    padded = "  " + "a\u200b" * 500 + "\r\n"
    assert check_plain_text(padded, TEST_NOTE_MAX) == ("a" * 500, None)
    assert refusal("a" * 501) is TextRefusal.TOO_LONG
    assert refusal("e\u0301" * 500) is None  # NFC makes each pair one character
    assert refusal("a\r\n" * 167) is None  # a CRLF counts once: 500 once stripped
    assert refusal("abc", limit=2) is TextRefusal.TOO_LONG


def test_an_email_address_or_a_phone_number_is_personal() -> None:
    assert refusal("Ask " + an_address("someone")) is TextRefusal.PERSONAL
    assert refusal("Call " + TEST_PHONE_DIGITS) is TextRefusal.PERSONAL


def test_a_phone_number_in_fullwidth_digits_is_personal() -> None:
    assert refusal("Call " + TEST_PHONE_DIGITS.translate(FULLWIDTH)) is TextRefusal.PERSONAL


def test_the_checks_come_in_order() -> None:
    address = an_address("someone")
    assert refusal("\x00" + "a" * 501 + " " + address) is TextRefusal.PLAIN
    assert refusal("a" * 501 + " " + address) is TextRefusal.TOO_LONG


def test_lines_tabs_and_a_clock_time_are_kept() -> None:
    text = "Two coats\r\n\tfired at 10:30:15, cone 6, 200 F then 250 F then 1000 F"
    assert check_plain_text(text, TEST_NOTE_MAX) == (text.replace("\r\n", "\n"), None)
