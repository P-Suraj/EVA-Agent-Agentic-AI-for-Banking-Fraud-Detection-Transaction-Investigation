"""
Phase 5 domain records for the agentic layer.

These sit *beside* the frozen Phase 1 simulator. Money never lives here: balances and posted
transactions stay in `BankingSimulator`. This layer only describes them (which account is a
merchant or biller, what category it is) and holds customer intent that is not money
(bills to pay, savings goals, disputes, stopped subscriptions).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Optional


@dataclass(frozen=True)
class Merchant:
    merchant_id: str
    name: str
    category: str
    account_id: str  # settlement account inside the simulator
    recurring: bool = False  # a subscription / standing instruction


@dataclass
class Bill:
    bill_id: str
    owner_user_id: str
    biller_name: str
    nickname: str  # how a customer would say it: "electricity", "credit card"
    category: str
    account_id: str  # biller settlement account inside the simulator
    amount: Decimal
    due_date: str  # ISO date (YYYY-MM-DD)
    status: str = "DUE"  # DUE | PAID
    paid_transaction_id: Optional[str] = None


@dataclass
class Goal:
    goal_id: str
    owner_user_id: str
    name: str
    target: Decimal
    saved: Decimal = Decimal("0.00")
    contributions: list[dict] = field(default_factory=list)

    @property
    def progress(self) -> float:
        return float(self.saved / self.target) if self.target > 0 else 0.0


@dataclass
class Dispute:
    dispute_id: str
    owner_user_id: str
    transaction_id: str
    amount: Decimal
    counterparty: str
    reason: str
    opened_at: str
    status: str = "UNDER_REVIEW"


@dataclass(frozen=True)
class Alert:
    """A proactive nudge. `action` is a sentence the customer can send to EVA in one click."""

    alert_id: str
    severity: str  # critical | warning | info
    agent: str  # which specialist raised it
    title: str
    body: str
    action: Optional[str] = None
    action_label: Optional[str] = None
