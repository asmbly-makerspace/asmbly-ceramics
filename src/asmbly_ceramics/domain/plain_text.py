"""The check for free text the studio keeps for good: a firing note's (#17) and a test
drop-off's note (#77, decision 0011).

Such a text holds no personal details: it is refused when it holds something shaped like
an email address or a phone number. The refusal is a kind, never a quote of the text;
each caller says it in its own words.
"""

import re
import unicodedata
from enum import StrEnum

from asmbly_ceramics.domain.limits import PHONE_DIGITS_MIN

_ALLOWED_CONTROLS = frozenset("\n\t")
# What people put between a phone number's digit groups, after `_for_phone_check`: any
# number of spaces, dots, dashes, slashes, colons, underscores and brackets.
_SEP = r"[ .\-/:_()]*"
# A clock time (`10:30`, `9:05:12`) is never part of a phone number: it is cut out first.
# Only an hour of one or two digits counts, so `NNNNNNNNNN:N` stays a phone number.
_CLOCK_TIME = re.compile(r"(?<!\d)\d{1,2}:\d{2}(?::\d{2})?(?!\d)", flags=re.ASCII)
_PHONE_SHAPES = re.compile(
    "|".join(
        (
            # A North American number, 3-3-4, with an optional leading 1. Its area code and
            # exchange start with 2 to 9, and an area code is never N00 or N11 (toll-free
            # N00 numbers are left out on purpose), so a ramp of 200, 250 and 1000 degrees
            # is kept. A ramp shaped 3-3-4 (three numbers of 3, 3 and 4 digits, with spaces
            # or slashes between) is refused as a phone number would be: a decision. Written
            # with units or commas it is kept.
            rf"(?<!\d)(?:1{_SEP})?[2-9](?!00|11)\d\d{_SEP}[2-9]\d\d{_SEP}\d{{4}}(?!\d)",
            # One unbroken group of as many digits as the drop-off form's shortest phone.
            rf"\d{{{PHONE_DIGITS_MIN},}}",
            # A leading +, then that many digits, however they are grouped.
            rf"\+{_SEP}\d(?:{_SEP}\d){{{PHONE_DIGITS_MIN - 1},}}",
        )
    ),
    flags=re.ASCII,
)
_MINUS = "\u2212"  # the minus sign, a math symbol rather than a dash (Pd)


class TextRefusal(StrEnum):
    EMPTY = "empty"
    PLAIN = "plain"  # a control character other than newline or tab
    TOO_LONG = "too_long"
    PERSONAL = "personal"  # shaped like an email address or a phone number


def check_plain_text(text: str, limit: int) -> tuple[str, TextRefusal | None]:
    """The cleaned text, and why it is refused, or None when it is fine: CRLF to LF, a
    line or paragraph separator as LF, invisible characters (Cf, Co, Cn, Cs) dropped,
    stripped, NFC. Refused when then empty, holding a control character but newline or
    tab, longer than `limit`, or holding something shaped like an email address or a
    phone number (looked for on `_for_phone_check`'s copy). Never quotes the text."""
    clean = "".join(_plain(c) for c in text.replace("\r\n", "\n").replace("\r", "\n"))
    clean = unicodedata.normalize("NFC", clean.strip())
    if not clean:
        return clean, TextRefusal.EMPTY
    if any(unicodedata.category(c) == "Cc" and c not in _ALLOWED_CONTROLS for c in clean):
        return clean, TextRefusal.PLAIN
    if len(clean) > limit:
        return clean, TextRefusal.TOO_LONG
    folded = _for_phone_check(clean)
    if _holds_email_address(folded) or _holds_phone_number(folded):
        return clean, TextRefusal.PERSONAL
    return clean, None


def _plain(c: str) -> str:
    """`c` as the text keeps it: a line or paragraph separator (Zl, Zp) as a newline, and
    an invisible character (format, private use, unassigned, surrogate: Cf, Co, Cn, Cs)
    dropped, as a drop-off's name drops them, so a zero-width space, soft hyphen, word
    joiner or bidi override never hides a phone number or reorders what staff read. A
    control character (Cc) is kept here, for `check_plain_text` to refuse."""
    category = unicodedata.category(c)
    if category in ("Zl", "Zp"):
        return "\n"
    if category.startswith("C") and category != "Cc":
        return ""
    return c


def _holds_email_address(text: str) -> bool:
    """Something shaped like `\\S+@\\S+\\.\\S+` in `text` (`_for_phone_check`'s copy, so a
    fullwidth or small `@` and a fullwidth dot count), found in one pass per word: that
    regex backtracks for seconds on a text of 2,000 `@`."""
    for word in text.split():
        at = word.find("@", 1)
        if at != -1 and "." in word[at + 2 : -1]:
            return True
    return False


def _holds_phone_number(text: str) -> bool:
    """Something shaped like a phone number (`_PHONE_SHAPES`) in `text`
    (`_for_phone_check`'s copy), clock times cut out."""
    return _PHONE_SHAPES.search(_CLOCK_TIME.sub(";", text)) is not None


def _for_phone_check(text: str) -> str:
    """A copy of `text` written as a phone check reads it: NFKC (fullwidth digits and
    brackets, a non-breaking space, a fullwidth or small `@`), then every other decimal
    digit as its ASCII digit, every dash as `-` and every space, tab or newline as ` `, so
    a number split over lines is still one. Never stored."""
    return "".join(_ascii_for_phone(c) for c in unicodedata.normalize("NFKC", text))


def _ascii_for_phone(c: str) -> str:
    if c.isascii():
        return " " if c in "\t\n" else c
    if c.isdecimal():
        return str(unicodedata.decimal(c))
    category = unicodedata.category(c)
    if category == "Pd" or c == _MINUS:
        return "-"
    if category == "Zs":
        return " "
    return c
