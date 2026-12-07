"""
Small deterministic text helpers: amount parsing, yes/no detection, account words.
"""

from __future__ import annotations

import re
from decimal import Decimal, InvalidOperation

_MULTIPLIERS = {"k": Decimal(1000), "thousand": Decimal(1000), "lakh": Decimal(100000), "lakhs": Decimal(100000),
                "lac": Decimal(100000), "crore": Decimal(10000000)}

# A number with an optional currency marker before it and an optional multiplier after it.
_AMOUNT_RE = re.compile(
    r"(?P<cur>₹|\brs\.?|\binr\b|\brupees?\b)?\s*"
    r"(?P<num>\d{1,3}(?:,\d{2,3})+(?:\.\d+)?|\d+(?:\.\d+)?)"
    r"(?:\s*(?P<mult>k|thousand|lakhs?|lac|crore)\b)?",
    re.IGNORECASE,
)


def parse_amounts(text: str) -> list[Decimal]:
    """Every money-like number in the text, normalised (₹5,000 -> 5000, 2k -> 2000, 1 lakh -> 100000)."""
    out: list[Decimal] = []
    for match in _AMOUNT_RE.finditer(text):
        start = match.start("num")
        prev = text[start - 1] if start > 0 else " "
        # Skip digits inside identifiers such as acc_123 or tx_0001.
        if not match.group("cur") and (prev.isalpha() or prev in "_."):
            continue
        try:
            value = Decimal(match.group("num").replace(",", ""))
        except InvalidOperation:
            continue
        mult = (match.group("mult") or "").lower()
        if mult:
            value *= _MULTIPLIERS[mult]
        out.append(value)
    return out


def first_amount(text: str) -> Decimal | None:
    amounts = [a for a in parse_amounts(text) if a > 0]
    return amounts[0] if amounts else None


_YES = re.compile(r"^\s*(yes|y|yeah|yep|confirm(ed)?|ok(ay)?|sure|go ahead|proceed|do it|please do)\b", re.I)
_NO = re.compile(r"^\s*(no|n|nope|cancel|stop|don'?t|do not|abort|never ?mind)\b", re.I)
_ANY_NO = re.compile(r"\b(no|nope|cancel|stop|don'?t|do not|abort|never ?mind)\b", re.I)


def is_affirmative(text: str) -> bool:
    return bool(_YES.match(text)) and not _ANY_NO.search(text)


def is_negative(text: str) -> bool:
    return bool(_NO.match(text))


def words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9_]+", text.lower()))


ACCOUNT_TYPE_WORDS = {
    "SAVINGS": {"savings", "saving"},
    "CHECKING": {"checking", "current", "salary", "chequing", "main"},
}


def mentioned_account_type(fragment: str) -> str | None:
    w = words(fragment)
    for acc_type, vocab in ACCOUNT_TYPE_WORDS.items():
        if w & vocab:
            return acc_type
    return None
