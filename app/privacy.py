"""Mask number-like secrets before caller speech reaches the model or memory.

This is a safety net for numbers only. Names, addresses and passwords cannot be
recognised reliably, so callers are also told to use a made-up identity.
"""
import re

MASK = "[number removed]"

_WORDS = "zero|oh|one|two|three|four|five|six|seven|eight|nine|double|triple"
_SPOKEN = re.compile(rf"\b(?:{_WORDS})(?:[\s,.-]+(?:{_WORDS})){{3,}}\b", re.I)
# Four or more digits, allowing separators: cards, codes, PINs, phone numbers.
_DIGITS = re.compile(r"(?<![\d$£€])\+?\(?\d(?:[\s().,-]{0,2}\d){3,}")
_YEAR = re.compile(r"(?:19|20)\d\d")
_GROUPED_AMOUNT = re.compile(r"\d{1,3}(?:,\d{3})+")
_MONEY_AFTER = re.compile(r"\s*(?:dollars|pounds|euros|shillings|bucks)\b", re.I)


def redact(text: str) -> str:
    def digits(m: re.Match) -> str:
        raw = m.group()
        if (_YEAR.fullmatch(raw) or _GROUPED_AMOUNT.fullmatch(raw)
                or _MONEY_AFTER.match(text_now, m.end())):
            return raw
        return MASK

    text_now = _SPOKEN.sub(MASK, text)
    return _DIGITS.sub(digits, text_now)
