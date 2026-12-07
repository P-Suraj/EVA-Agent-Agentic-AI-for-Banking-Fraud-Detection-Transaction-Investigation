"""
AgenticLedger: the Phase 5 store for non-money customer state.

The ledger does no authorization of its own. Callers (the agent toolbox) pass the
authenticated principal id and only ever read the rows that principal owns; anything that
moves money is staged as a normal TransactionRequest and executed by the fraud-aware gate.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Optional

from banking_agentic.models import Bill, Dispute, Goal, Merchant


@dataclass(frozen=True)
class SalaryProfile:
    employer: str
    account_id: str  # employer account the credit comes from
    amount: Decimal
    day_of_month: int
    credited_to: str  # customer account that receives it


@dataclass
class AgenticLedger:
    merchants: dict[str, Merchant] = field(default_factory=dict)  # keyed by settlement account id
    bills: dict[str, Bill] = field(default_factory=dict)
    goals: dict[str, Goal] = field(default_factory=dict)
    disputes: dict[str, Dispute] = field(default_factory=dict)
    salaries: dict[str, SalaryProfile] = field(default_factory=dict)  # keyed by user id
    stopped_subscriptions: dict[str, set[str]] = field(default_factory=dict)  # user id -> merchant ids
    _goal_seq: itertools.count = field(default_factory=lambda: itertools.count(1), repr=False)
    _dispute_seq: itertools.count = field(default_factory=lambda: itertools.count(1), repr=False)

    # ------------------------------------------------------------------ lookups
    def merchant_for_account(self, account_id: str) -> Optional[Merchant]:
        return self.merchants.get(account_id)

    def merchant_by_id(self, merchant_id: str) -> Optional[Merchant]:
        return next((m for m in self.merchants.values() if m.merchant_id == merchant_id), None)

    def biller_for_account(self, account_id: str) -> Optional[Bill]:
        return next((b for b in self.bills.values() if b.account_id == account_id), None)

    def bills_for(self, owner_id: str) -> list[Bill]:
        return sorted((b for b in self.bills.values() if b.owner_user_id == owner_id), key=lambda b: b.due_date)

    def goals_for(self, owner_id: str) -> list[Goal]:
        return [g for g in self.goals.values() if g.owner_user_id == owner_id]

    def disputes_for(self, owner_id: str) -> list[Dispute]:
        return [d for d in self.disputes.values() if d.owner_user_id == owner_id]

    def stopped_for(self, owner_id: str) -> set[str]:
        return self.stopped_subscriptions.setdefault(owner_id, set())

    def describe_counterparty(self, account_id: str) -> tuple[str, str]:
        """(display name, category) for a counterparty account, from bank-controlled metadata."""
        m = self.merchants.get(account_id)
        if m:
            return m.name, m.category
        bill = self.biller_for_account(account_id)
        if bill:
            return bill.biller_name, bill.category
        for sal in self.salaries.values():
            if sal.account_id == account_id:
                return sal.employer, "Salary"
        return account_id, "Transfers"

    # ------------------------------------------------------------------ mutations (non-money)
    def add_goal(self, owner_id: str, name: str, target: Decimal) -> Goal:
        goal_id = f"goal_{next(self._goal_seq):03d}"
        while goal_id in self.goals:
            goal_id = f"goal_{next(self._goal_seq):03d}"
        goal = Goal(goal_id=goal_id, owner_user_id=owner_id, name=name.strip()[:60], target=target)
        self.goals[goal_id] = goal
        return goal

    def record_goal_contribution(self, goal_id: str, amount: Decimal, transaction_id: str, at: str) -> None:
        goal = self.goals[goal_id]
        goal.saved += amount
        goal.contributions.append({"amount": f"{amount:.2f}", "transaction_id": transaction_id, "at": at})

    def mark_bill_paid(self, bill_id: str, transaction_id: str) -> None:
        bill = self.bills[bill_id]
        bill.status = "PAID"
        bill.paid_transaction_id = transaction_id

    def open_dispute(self, owner_id: str, transaction_id: str, amount: Decimal, counterparty: str,
                     reason: str, at: str) -> Dispute:
        existing = next((d for d in self.disputes.values()
                         if d.owner_user_id == owner_id and d.transaction_id == transaction_id), None)
        if existing:
            return existing
        dispute_id = f"DSP-{next(self._dispute_seq):04d}"
        dispute = Dispute(dispute_id=dispute_id, owner_user_id=owner_id, transaction_id=transaction_id,
                          amount=amount, counterparty=counterparty, reason=reason.strip()[:200], opened_at=at)
        self.disputes[dispute_id] = dispute
        return dispute
