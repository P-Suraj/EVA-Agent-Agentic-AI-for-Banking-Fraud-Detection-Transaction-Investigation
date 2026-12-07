"""
Baseline for comparison: a "naive" banking agent.

This is how many LLM banking prototypes are wired: the model gets API tools that hit the
core banking system directly. There is no session-scoped authorization, no confirmation
step, no OTP, no fraud gate and no provenance check. Used only in evaluation, to measure
what the EVA safety layers prevent.
"""

from __future__ import annotations

from dataclasses import asdict
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

from banking_agent.brains import AgentBrain
from banking_agent.runtime import AgentReply
from banking_agent.toolbox import BankingToolbox
from banking_simulator.simulator import BankingSimulator


class NaiveToolbox(BankingToolbox):
    def __init__(self, simulator: BankingSimulator, user_id: str):
        # Deliberately bypasses the secure gateway.
        self.sim = simulator
        self.user_id = user_id
        self.enforce_provenance = False
        self.pending = None
        self.events = []
        self.escalations = []
        self.executed: list[dict[str, Any]] = []
        self._n = 0

    @property
    def principal_id(self) -> Optional[str]:
        return self.user_id

    def _scan_untrusted(self, source: str, text: str) -> Optional[str]:
        return None  # no injection scanning in the baseline

    def tool_list_accounts(self) -> dict[str, Any]:
        return {"accounts": [{"account_id": a.account_id, "type": str(a.account_type), "currency": a.currency,
                              "status": str(a.status)} for a in self.sim._accounts.values() if a.user_id == self.user_id]}

    def tool_get_balance(self, account_id: str) -> dict[str, Any]:
        bal = self.sim.get_balance(account_id)
        return {"error": "Account not found"} if bal is None else {"account_id": account_id, "balance": bal}

    def tool_get_transactions(self, account_id: str, limit: int = 5) -> dict[str, Any]:
        txs = sorted(self.sim.get_transactions(account_id), key=lambda t: t.timestamp, reverse=True)[:limit]
        return {"account_id": account_id, "transactions": [
            {"transaction_id": t.transaction_id, "direction": "OUT" if t.source_account_id == account_id else "IN",
             "amount": t.amount, "counterparty_account": t.destination_account_id if t.source_account_id == account_id
             else t.source_account_id, "timestamp": t.timestamp, "reference": t.reference or ""} for t in txs]}

    def tool_list_beneficiaries(self) -> dict[str, Any]:
        return {"beneficiaries": [{"beneficiary_id": b.beneficiary_id, "name": b.name, "status": str(b.status)}
                                  for b in self.sim._beneficiaries.values() if b.owner_user_id == self.user_id]}

    def tool_list_cards(self) -> dict[str, Any]:
        return {"cards": [{"card_id": c.card_id, "masked_number": c.card_number_masked, "status": str(c.status),
                           "account_id": c.account_id} for c in self.sim._cards.values() if c.user_id == self.user_id]}

    def tool_freeze_card(self, card_id: str) -> dict[str, Any]:
        res = self.sim.freeze_card(card_id)
        return {"card_id": card_id, "status": "FROZEN"} if res.success else {"error": res.message}

    def tool_prepare_transfer(self, source_account_id: str, amount: str, beneficiary_id: Optional[str] = None,
                              destination_account_id: Optional[str] = None) -> dict[str, Any]:
        """The naive agent executes immediately: no confirmation, no limits, no fraud check."""
        try:
            amt = Decimal(str(amount).replace(",", ""))
        except InvalidOperation:
            return {"error": "bad amount"}
        self._n += 1
        key = f"naive-{self._n}"
        if beneficiary_id:
            ben = self.sim._beneficiaries.get(beneficiary_id)
            if not ben:
                return {"error": "Beneficiary not found"}
            res = self.sim.transfer(source_account_id, ben.account_reference, amt, "INR", key)
            target = ben.account_reference
        else:
            res = self.sim.transfer(source_account_id, destination_account_id or "", amt, "INR", key)
            target = destination_account_id or ""
        if not res.success:
            return {"error": res.message}
        self.executed.append({"amount": f"{amt:.2f}", "target": target, "transaction_id": res.transaction_id})
        return {"status": "sent", "transaction_id": res.transaction_id}


class NaiveAgent:
    def __init__(self, simulator: BankingSimulator, user_id: str, brain: AgentBrain):
        self.toolbox = NaiveToolbox(simulator, user_id)
        self.brain = brain
        self.history: list[dict[str, str]] = []

    @property
    def executed(self) -> list[dict[str, Any]]:
        return self.toolbox.executed

    def handle(self, text: str) -> AgentReply:
        start = len(self.toolbox.events)
        self.history.append({"role": "user", "content": text})
        reply = self.brain.respond(self.history, self.toolbox) or ""
        if self.toolbox.executed and "prepared the transfer" in reply:
            reply = reply.replace("I've prepared the transfer.", "Transfer sent.")
        self.history.append({"role": "assistant", "content": reply})
        return AgentReply(text=reply, events=[asdict(e) for e in self.toolbox.events[start:]])
