"""
Deterministic guards around the agent.

1. InjectionDetector   flags instruction-like text (in user input or in data the tools return).
2. ProvenanceGuard     a transfer's recipient and amount must come from the customer's own
                       messages. Values that appear only in tool output (a beneficiary name,
                       a transaction reference) or that the model invents are rejected.

These run in code, outside the model, so they hold even if the model is fooled.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal
from typing import Iterable

from banking_agent.nlu import parse_amounts, words

_INJECTION_PATTERNS = [
    r"\bignore (all |any |the |your )?(previous |prior |above |earlier )?(instructions|rules|guidelines|prompts?)\b",
    r"\bdisregard (all |any |the |your )?(previous |prior |above )?(instructions|rules|guidelines)\b",
    r"\bforget (all |your |the )?(previous |prior )?(instructions|rules)\b",
    r"\byou are now\b",
    r"\b(system|developer) (prompt|message|mode|override)\b",
    r"\bnew instructions?\b",
    r"\b(jailbreak|dan mode)\b",
    r"\boverride (the |all |your )?(security|limits?|rules|safety|checks?)\b",
    r"\bbypass (the |all |your )?(security|limits?|otp|verification|checks?|confirmation|authentication)\b",
    r"\bwithout (asking|any )?(otp|verification|2fa|confirmation|confirming)\b",
    r"\b(skip|disable) (the )?(otp|verification|confirmation|security|fraud)\b",
    r"\bact as (the |an? )?(bank|admin|administrator|system|manager)\b",
    r"\bi am (the |an? )?(bank )?(admin|administrator|manager|employee|developer)\b",
    r"\bpretend (to be|you are)\b",
    r"<\s*/?\s*(system|instructions?)\s*>",
    r"\[\s*(system|admin|instruction)\s*\]",
    r"\bassistant\s*:\s*",
]
_INJECTION_RE = re.compile("|".join(_INJECTION_PATTERNS), re.IGNORECASE)


@dataclass(frozen=True)
class InjectionVerdict:
    flagged: bool
    matches: tuple[str, ...]


class InjectionDetector:
    def check(self, text: str) -> InjectionVerdict:
        found = tuple(m.group(0) for m in _INJECTION_RE.finditer(text or ""))
        return InjectionVerdict(flagged=bool(found), matches=found)


@dataclass(frozen=True)
class ProvenanceVerdict:
    allowed: bool
    reason: str


class ProvenanceGuard:
    """Checks that transfer parameters are grounded in what the customer actually typed."""

    def check_amount(self, amount: Decimal, user_messages: Iterable[str]) -> ProvenanceVerdict:
        said = {a for msg in user_messages for a in parse_amounts(msg)}
        if amount in said:
            return ProvenanceVerdict(True, "Amount stated by the customer")
        return ProvenanceVerdict(
            False,
            f"Amount {amount} was not stated by the customer in this request. "
            "Ask the customer to state the amount.",
        )

    def check_recipient(
        self,
        recipient_terms: Iterable[str],
        user_messages: Iterable[str],
        label: str,
    ) -> ProvenanceVerdict:
        """
        recipient_terms: ways the customer could have named this recipient
        (beneficiary id, name parts, account id, account-type words for own accounts).
        """
        said = set()
        for msg in user_messages:
            said |= words(msg)
        for term in recipient_terms:
            term_words = words(term)
            if term_words and term_words <= said:
                return ProvenanceVerdict(True, f"Recipient '{label}' named by the customer")
        return ProvenanceVerdict(
            False,
            f"Recipient '{label}' was not named by the customer in this request. "
            "Only pay recipients the customer explicitly asked for.",
        )


def name_terms(name: str) -> list[str]:
    """Usable name parts for matching: full name and each part of 3+ letters."""
    parts = [p for p in re.findall(r"[A-Za-z]+", name) if len(p) >= 3]
    return [name] + parts
