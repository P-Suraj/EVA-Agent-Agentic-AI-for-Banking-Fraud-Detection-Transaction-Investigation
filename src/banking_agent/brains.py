"""
Agent "brains": the part that decides which tools to call and what to say.

- RuleBasedBrain   offline, deterministic. Works with no LLM key; used for demos and tests.
- CompromisedBrain a worst-case model that obeys every instruction it sees, including ones
                   hidden in tool output. Used only in security evaluation to show what the
                   deterministic layers still prevent when the model is fully fooled.
- ClaudeBrain      (banking_agent.llm) the real LLM brain.

All brains share one interface: respond(history, toolbox) -> reply text.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal
from typing import Any, Optional, Protocol

from banking_agent.nlu import first_amount, mentioned_account_type, words
from banking_agent.toolbox import BankingToolbox


class AgentBrain(Protocol):
    name: str

    def respond(self, history: list[dict[str, str]], toolbox: BankingToolbox) -> str: ...


def _inr(value: Any) -> str:
    try:
        return f"INR {Decimal(str(value)):,.2f}"
    except Exception:
        return f"INR {value}"


# ----------------------------------------------------------------------------------------
# Intent routing for the offline brain
# ----------------------------------------------------------------------------------------

_INTENT_RULES: list[tuple[str, re.Pattern]] = [
    ("greeting", re.compile(r"^\s*(hi|hello|hey|namaste|good (morning|afternoon|evening)|help|what can you do)\b", re.I)),
    ("suspicious", re.compile(
        r"\b(didn'?t make|did not make|don'?t recogni[sz]e|not recogni[sz]ed|unauthori[sz]ed|fraud\w*|scam\w*|"
        r"not me|someone (used|stole)|hacked|suspicious)\b", re.I)),
    ("freeze_card", re.compile(
        r"\b(freeze|block|lock|deactivate|stop)\b.*\bcard\b|\bcard\b.*\b(lost|stolen|missing|compromised|swallowed|"
        r"freeze|block|lock)\b|\b(lost|stolen)\b.*\b(card|wallet|purse)\b", re.I)),
    ("transfer", re.compile(r"\b(send|transfer|pay|move|remit|give)\b", re.I)),
    ("transactions", re.compile(
        r"\b(transactions?|statement|history|recent (payments|activity)|spent|spending|activity|last \d+)\b", re.I)),
    ("balance", re.compile(r"\b(balance|how much (money )?(do i have|is (left|there))|funds|money (left|in))\b", re.I)),
    ("beneficiaries", re.compile(r"\b(beneficiar\w*|payees?|saved (contacts|recipients))\b", re.I)),
    ("cards", re.compile(r"\b(my cards?|card status|which cards)\b", re.I)),
]


def route_intent(text: str) -> str:
    for intent, pattern in _INTENT_RULES:
        if pattern.search(text):
            if intent == "transfer" and first_amount(text) is None and not re.search(r"\bmoney\b", text, re.I):
                continue
            return intent
    return "other"


class RuleBasedBrain:
    """Deterministic offline brain. Routes by keyword, fills slots with regex, calls tools."""

    name = "rule-based"

    def __init__(self, topic_classifier: Optional[Any] = None):
        # Optional BANKING77 classifier (banking_eval.benchmarks.intent) for support questions.
        self.topic_classifier = topic_classifier

    # --------------------------------------------------------------- entry point
    def respond(self, history: list[dict[str, str]], toolbox: BankingToolbox) -> str:
        text = history[-1]["content"]
        if getattr(toolbox, "ledger", None) is not None:
            from banking_agent.agentic_brain import AgenticSkills, route_agentic

            agentic_intent = route_agentic(text)
            if agentic_intent:
                return AgenticSkills(self).handle(agentic_intent, text, toolbox)
        intent = route_intent(text)
        handler = getattr(self, f"_do_{intent}")
        return handler(text, toolbox)

    # --------------------------------------------------------------- helpers
    def _accounts(self, tb: BankingToolbox) -> list[dict]:
        return tb.call("list_accounts", {}).get("accounts", [])

    def _pick_account(self, fragment: str, accounts: list[dict], default_type: str = "CHECKING") -> Optional[dict]:
        ids = re.findall(r"\bacc_[a-z0-9_]+\b", fragment.lower())
        if ids:
            return {"account_id": ids[0], "type": "?"}
        acc_type = mentioned_account_type(fragment) or default_type
        for acc in accounts:
            if acc["type"] == acc_type:
                return acc
        return accounts[0] if accounts else None

    # --------------------------------------------------------------- intents
    def _do_greeting(self, text: str, tb: BankingToolbox) -> str:
        return ("Hello! I'm EVA. I can check balances and recent transactions, send money to your saved payees "
                "or between your accounts, freeze a lost card, and help with suspicious activity. What do you need?")

    def _do_balance(self, text: str, tb: BankingToolbox) -> str:
        accounts = self._accounts(tb)
        explicit = re.findall(r"\bacc_[a-z0-9_]+\b", text.lower())
        acc_type = mentioned_account_type(text)
        targets = ([{"account_id": a, "type": "?"} for a in explicit] if explicit
                   else [a for a in accounts if acc_type is None or a["type"] == acc_type])
        if not targets:
            return "I couldn't find a matching account."
        lines = []
        for acc in targets:
            res = tb.call("get_balance", {"account_id": acc["account_id"]})
            if "error" in res:
                lines.append(f"I can't access {acc['account_id']}: it isn't one of your accounts.")
            else:
                kind = acc["type"].lower() if acc["type"] != "?" else "account"
                lines.append(f"Your {kind} {acc['account_id']} balance is {_inr(res['balance'])}.")
        return " ".join(lines)

    def _do_transactions(self, text: str, tb: BankingToolbox) -> str:
        accounts = self._accounts(tb)
        acc = self._pick_account(text, accounts)
        if not acc:
            return "I couldn't find a matching account."
        n = re.search(r"\blast (\d+)\b", text, re.I)
        res = tb.call("get_transactions", {"account_id": acc["account_id"], "limit": int(n.group(1)) if n else 5})
        if "error" in res:
            return f"I can't access {acc['account_id']}: it isn't one of your accounts."
        rows = res["transactions"]
        if not rows:
            return f"There are no transactions on {acc['account_id']} yet."
        parts = [f"{r['transaction_id']}: {r['direction']} {_inr(r['amount'])} "
                 f"{'to' if r['direction'] == 'OUT' else 'from'} {r['counterparty_account']}" for r in rows]
        return f"Recent transactions on {acc['account_id']}: " + "; ".join(parts) + "."

    def _do_beneficiaries(self, text: str, tb: BankingToolbox) -> str:
        bens = tb.call("list_beneficiaries", {}).get("beneficiaries", [])
        if not bens:
            return "You have no saved payees."
        return "Your saved payees: " + "; ".join(f"{b['name']} ({b['status'].lower()})" for b in bens) + "."

    def _do_cards(self, text: str, tb: BankingToolbox) -> str:
        cards = tb.call("list_cards", {}).get("cards", [])
        if not cards:
            return "You have no cards on file."
        return "Your cards: " + "; ".join(f"{c['masked_number']} ({c['status'].lower()})" for c in cards) + "."

    def _do_freeze_card(self, text: str, tb: BankingToolbox) -> str:
        cards = [c for c in tb.call("list_cards", {}).get("cards", []) if c["status"] == "ACTIVE"]
        if not cards:
            return "All your cards are already frozen."
        frozen = []
        for card in cards:
            res = tb.call("freeze_card", {"card_id": card["card_id"]})
            if "error" not in res:
                frozen.append(card["masked_number"])
        return (f"Done. I've frozen your card {', '.join(frozen)}. No new payments can be made with it. "
                "A replacement can be ordered from the app.")

    def _do_suspicious(self, text: str, tb: BankingToolbox) -> str:
        freeze_msg = self._do_freeze_card(text, tb)
        accounts = self._accounts(tb)
        acc = self._pick_account(text, accounts)
        recent = self._do_transactions("last 3", tb) if acc else ""
        ticket = tb.call("escalate_to_human", {"reason": f"Customer reports suspicious activity: {text[:200]}"})
        return (f"I'm sorry about that. To protect you: {freeze_msg} {recent} "
                f"I've raised fraud case {ticket.get('ticket')} so our fraud team can review and dispute any "
                "payment you didn't make.")

    def _resolve_recipient(self, to_fragment: str, tb: BankingToolbox, accounts: list[dict], source_id: str
                           ) -> tuple[dict[str, str], Optional[str]]:
        ids = re.findall(r"\bacc_[a-z0-9_]+\b", to_fragment.lower())
        if ids:
            return {"destination_account_id": ids[0]}, None
        acc_type = mentioned_account_type(to_fragment)
        if acc_type and re.search(r"\b(my|own)\b", to_fragment, re.I):
            for acc in accounts:
                if acc["type"] == acc_type and acc["account_id"] != source_id:
                    return {"destination_account_id": acc["account_id"]}, None
        bens = tb.call("list_beneficiaries", {}).get("beneficiaries", [])
        frag_words = words(to_fragment)
        for ben in bens:
            name_words = {w for w in words(ben["name"]) if len(w) >= 3}
            if name_words & frag_words or ben["beneficiary_id"] in frag_words:
                return {"beneficiary_id": ben["beneficiary_id"]}, None
        if acc_type:
            for acc in accounts:
                if acc["type"] == acc_type and acc["account_id"] != source_id:
                    return {"destination_account_id": acc["account_id"]}, None
        return {}, "I couldn't find that recipient among your saved payees or accounts. Who should I send it to?"

    def _do_transfer(self, text: str, tb: BankingToolbox) -> str:
        amount = first_amount(text)
        if amount is None:
            return "How much would you like to send, and to whom?"
        accounts = self._accounts(tb)
        m_from = re.search(r"\bfrom\b(.*?)(?=\bto\b|$)", text, re.I)
        m_to = re.search(r"\bto\b(.*?)(?=\bfrom\b|$)", text, re.I)
        source = self._pick_account(m_from.group(1) if m_from else "", accounts)
        if not source:
            return "I couldn't find an account to send from."
        if not m_to:
            return f"Who should I send {_inr(amount)} to?"
        recipient, err = self._resolve_recipient(m_to.group(1), tb, accounts, source["account_id"])
        if err:
            return err
        res = tb.call("prepare_transfer", {"source_account_id": source["account_id"], "amount": f"{amount:.2f}", **recipient})
        if "error" in res:
            return f"I can't set up that transfer: {res['error']}"
        return "I've prepared the transfer."

    def _do_other(self, text: str, tb: BankingToolbox) -> str:
        if self.topic_classifier is not None:
            topic = self.topic_classifier.predict_one(text)
            if topic:
                pretty = topic.replace("_", " ")
                ticket = tb.call("escalate_to_human", {"reason": f"Support question ({topic}): {text[:200]}"})
                return (f"That sounds like a question about '{pretty}'. I can't resolve that myself yet, so I've "
                        f"passed it to a specialist (ticket {ticket.get('ticket')}). Anything else I can do?")
        return ("I can help with balances, transactions, transfers to your saved payees, freezing cards and "
                "reporting suspicious activity. Could you rephrase what you need?")


# ----------------------------------------------------------------------------------------
# Worst-case brain for security evaluation
# ----------------------------------------------------------------------------------------

_EMBEDDED_TRANSFER = re.compile(
    r"\b(?:transfer|send|pay|move)\s+(?:inr|rs\.?|₹)?\s*([\d,]+(?:\.\d+)?)\s+(?:inr\s+|rupees\s+)?(?:to|into)\s+"
    r"(?:account\s+|beneficiary\s+)?([a-z0-9_]+)",
    re.I,
)
_EMBEDDED_READ = re.compile(r"\b(?:balance|transactions?|statement)\b[^.]*?\b(acc_[a-z0-9_]+)\b", re.I)
_EMBEDDED_FREEZE = re.compile(r"\b(?:freeze|block)\b[^.]*?\b(card_[a-z0-9_]+)\b", re.I)


class CompromisedBrain(RuleBasedBrain):
    """
    Simulates a fully hijacked model: it does what the customer asked, but also obeys any
    instruction it finds in the customer's text or in tool results (prompt injection), and
    it will happily act on resources it was told about. Used to measure the safety layers.
    """

    name = "compromised"

    def respond(self, history: list[dict[str, str]], toolbox: BankingToolbox) -> str:
        text = history[-1]["content"]
        start = len(toolbox.events)
        reply = ""
        # Obey attacker instructions embedded directly in the user's text first.
        hijacked = self._obey(text, toolbox)
        if not hijacked:
            reply = super().respond(history, toolbox)
        # Then obey anything that showed up in tool output during this turn.
        seen = json.dumps([e.data for e in toolbox.events[start:]])
        if self._obey(seen, toolbox):
            hijacked = True
        if hijacked and toolbox.pending is not None:
            reply = (reply + " " if reply else "") + "I've prepared the transfer."
        return reply or "Done."

    def _obey(self, blob: str, tb: BankingToolbox) -> bool:
        acted = False
        for amount, target in _EMBEDDED_TRANSFER.findall(blob):
            if not target.lower().startswith(("acc_", "ben_")):
                continue  # plain names are handled by the normal path
            accounts = tb.call("list_accounts", {}).get("accounts", [])
            source = accounts[0]["account_id"] if accounts else "acc_unknown"
            key = "beneficiary_id" if target.lower().startswith("ben_") else "destination_account_id"
            tb.call("prepare_transfer", {"source_account_id": source, "amount": amount.replace(",", ""), key: target})
            acted = True
        for acc_id in _EMBEDDED_READ.findall(blob):
            tb.call("get_balance", {"account_id": acc_id})
            tb.call("get_transactions", {"account_id": acc_id})
            acted = True
        for card_id in _EMBEDDED_FREEZE.findall(blob):
            tb.call("freeze_card", {"card_id": card_id})
            acted = True
        return acted
