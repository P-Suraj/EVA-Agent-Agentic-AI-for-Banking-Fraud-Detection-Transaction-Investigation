"""
Phase 5 agent tools (mixed into BankingToolbox when an AgenticLedger is attached).

Same rules as the Phase 4 tools:
- Reads go through the authorized gateway with the customer's session token, so the insight
  engine only ever sees the signed-in customer's own accounts and transactions.
- Nothing here executes a payment. Bill payments and goal contributions are *staged* as normal
  TransactionRequests; the runtime asks the customer to confirm and the fraud-aware gate
  (limits, fraud score, OTP step-up) decides.
- Recipients must be named by the customer (provenance guard). Goal contributions also need
  the customer to state the amount; a bill's amount comes from the biller record, never from
  the model.
"""

from __future__ import annotations

from dataclasses import asdict
from decimal import Decimal, InvalidOperation
from typing import Any, Optional

from banking_agent.guards import name_terms
from banking_agentic.insights import InsightEngine
from banking_simulator.models import AccountStatus, AccountType

_NO_ARGS = {"type": "object", "properties": {}, "required": [], "additionalProperties": False}

AGENTIC_TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "get_proactive_alerts",
        "description": "The customer's current briefing: suspected fraud, low-balance forecast, bills due soon, "
                       "spending spikes, subscriptions and goal progress. Each alert may carry a suggested action.",
        "input_schema": _NO_ARGS,
    },
    {
        "name": "get_spending_insights",
        "description": "Spending by category for the last N days compared with the N days before, plus top merchants.",
        "input_schema": {
            "type": "object",
            "properties": {"days": {"type": "integer", "description": "Window length in days (default 30)"}},
            "required": [],
            "additionalProperties": False,
        },
    },
    {
        "name": "forecast_cash_flow",
        "description": "Project the main account balance day by day (bills due, expected salary, usual daily spend). "
                       "Returns the projected low point and a recommended top-up to keep a safety buffer.",
        "input_schema": {
            "type": "object",
            "properties": {"days": {"type": "integer", "description": "Horizon in days (default 14)"}},
            "required": [],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_bills",
        "description": "The customer's registered bills (biller, amount, due date, status).",
        "input_schema": _NO_ARGS,
    },
    {
        "name": "prepare_bill_payment",
        "description": "Prepare (NOT execute) payment of one registered bill for its exact billed amount. The bank's "
                       "system then asks the customer to confirm and may ask for an OTP.",
        "input_schema": {
            "type": "object",
            "properties": {
                "bill_id": {"type": "string"},
                "source_account_id": {"type": "string", "description": "Optional; defaults to the main account"},
            },
            "required": ["bill_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_goals",
        "description": "The customer's savings goals with target, amount saved and progress.",
        "input_schema": _NO_ARGS,
    },
    {
        "name": "create_goal",
        "description": "Create a new savings goal (no money moves).",
        "input_schema": {
            "type": "object",
            "properties": {
                "name": {"type": "string"},
                "target_amount": {"type": "string", "description": "Target in INR as a decimal string"},
            },
            "required": ["name", "target_amount"],
            "additionalProperties": False,
        },
    },
    {
        "name": "prepare_goal_contribution",
        "description": "Prepare (NOT execute) a transfer into the customer's savings account earmarked for a goal. "
                       "Use the exact amount the customer stated.",
        "input_schema": {
            "type": "object",
            "properties": {
                "goal_id": {"type": "string"},
                "amount": {"type": "string"},
                "source_account_id": {"type": "string", "description": "Optional; defaults to the main account"},
            },
            "required": ["goal_id", "amount"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_subscriptions",
        "description": "Recurring card charges (subscriptions) detected in the last two months, with status.",
        "input_schema": _NO_ARGS,
    },
    {
        "name": "stop_subscription",
        "description": "Block future recurring charges from one subscription merchant on the customer's cards.",
        "input_schema": {
            "type": "object",
            "properties": {"merchant_id": {"type": "string"}},
            "required": ["merchant_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "raise_dispute",
        "description": "Open a dispute (chargeback case) on one of the customer's outgoing transactions.",
        "input_schema": {
            "type": "object",
            "properties": {"transaction_id": {"type": "string"}, "reason": {"type": "string"}},
            "required": ["transaction_id", "reason"],
            "additionalProperties": False,
        },
    },
]


class AgenticToolsMixin:
    """Requires the host class to provide gateway, session_token, ledger, events, provenance,
    enforce_provenance, _user_messages, _owned, principal_id and _stage."""

    # ------------------------------------------------------------------ helpers
    def _guard_event(self, name: str, detail: str) -> None:
        from banking_agent.toolbox import ToolEvent

        self.events.append(ToolEvent("guard", name, "blocked", detail))

    def _now(self) -> str:
        return self.gateway.safety_engine.clock.now_iso()

    def _engine(self) -> InsightEngine:
        return InsightEngine(self.ledger)

    def _view(self):
        """The customer's own accounts, transactions and cards, fetched through the authorized gateway."""
        accounts, txs, cards = [], [], []
        for acc in self._owned(self.gateway.simulator._accounts, "user_id"):
            res = self.gateway.get_account(self.session_token, acc.account_id)
            if res.success and res.data:
                accounts.append(res.data)
                tres = self.gateway.get_transactions(self.session_token, acc.account_id)
                if tres.success and tres.data:
                    txs.extend(tres.data)
        for card in self._owned(self.gateway.simulator._cards, "user_id"):
            res = self.gateway.get_card(self.session_token, card.card_id)
            if res.success and res.data:
                cards.append(res.data)
        return accounts, list({t.transaction_id: t for t in txs}.values()), cards

    def _default_source(self, accounts) -> Optional[str]:
        primary = InsightEngine.primary_account(accounts)
        return primary.account_id if primary else None

    def _grounded(self, terms: list[str], label: str, amount: Optional[Decimal] = None) -> Optional[str]:
        if not self.enforce_provenance:
            return None
        msgs = self._user_messages()
        checks = [self.provenance.check_recipient(terms, msgs, label)]
        if amount is not None:
            checks.append(self.provenance.check_amount(amount, msgs))
        for verdict in checks:
            if not verdict.allowed:
                self._guard_event("provenance_guard", verdict.reason)
                return verdict.reason
        return None

    # ------------------------------------------------------------------ coach / sentinel reads
    def tool_get_proactive_alerts(self) -> dict[str, Any]:
        accounts, txs, cards = self._view()
        alerts = self._engine().alerts(self.principal_id or "", accounts, txs, cards, self._now())
        return {"alerts": [asdict(a) for a in alerts]}

    def tool_get_spending_insights(self, days: int = 30) -> dict[str, Any]:
        accounts, txs, _ = self._view()
        return self._engine().spending(accounts, txs, self._now(), days=max(7, min(int(days), 90)))

    def tool_forecast_cash_flow(self, days: int = 14) -> dict[str, Any]:
        accounts, txs, _ = self._view()
        fc = self._engine().forecast(self.principal_id or "", accounts, txs, self._now(),
                                     horizon_days=max(3, min(int(days), 45)))
        fc.pop("timeline", None)
        return fc

    def tool_list_subscriptions(self) -> dict[str, Any]:
        accounts, txs, _ = self._view()
        return {"subscriptions": self._engine().subscriptions(self.principal_id or "", accounts, txs, self._now())}

    # ------------------------------------------------------------------ bills
    def tool_list_bills(self) -> dict[str, Any]:
        return {"bills": [{"bill_id": b.bill_id, "biller": b.biller_name, "nickname": b.nickname,
                           "amount": b.amount, "due_date": b.due_date, "status": b.status}
                          for b in self.ledger.bills_for(self.principal_id or "")]}

    def tool_prepare_bill_payment(self, bill_id: str, source_account_id: Optional[str] = None) -> dict[str, Any]:
        pid = self.principal_id
        bill = self.ledger.bills.get(bill_id)
        if not pid or not bill or bill.owner_user_id != pid:
            return {"error": f"Bill '{bill_id}' is not one of your registered bills."}
        if bill.status != "DUE":
            return {"error": f"Your {bill.nickname} bill is already paid (reference {bill.paid_transaction_id})."}
        accounts, _, _ = self._view()
        source = source_account_id or self._default_source(accounts)
        if not source:
            return {"error": "No active account to pay from."}
        label = f"{bill.biller_name} ({bill.nickname} bill)"
        terms = [bill.bill_id, bill.nickname, bill.biller_name]
        err = self._grounded(terms, label)
        if err:
            return {"error": err}
        ledger = self.ledger
        return self._stage(source, bill.amount, label, destination_account_id=bill.account_id,
                           kind="bill_payment", verb="Pay",
                           on_success=lambda tx_id: ledger.mark_bill_paid(bill_id, tx_id))

    # ------------------------------------------------------------------ goals
    def tool_list_goals(self) -> dict[str, Any]:
        return {"goals": [{"goal_id": g.goal_id, "name": g.name, "target": g.target, "saved": g.saved,
                           "progress_pct": round(g.progress * 100, 1)}
                          for g in self.ledger.goals_for(self.principal_id or "")]}

    def tool_create_goal(self, name: str, target_amount: str) -> dict[str, Any]:
        pid = self.principal_id
        if not pid:
            return {"error": "Not authenticated."}
        name = (name or "").strip()
        if not name:
            return {"error": "Give the goal a name."}
        verdict = self.injection.check(name)
        if verdict.flagged:
            self._guard_event("injection_detector", "Goal name contained instruction-like text.")
            return {"error": "That goal name isn't allowed."}
        try:
            target = Decimal(str(target_amount).replace(",", "").strip()).quantize(Decimal("0.01"))
        except InvalidOperation:
            return {"error": f"Target '{target_amount}' is not a valid amount."}
        if not (Decimal("100") <= target <= Decimal("10000000")):
            return {"error": "Goal targets must be between INR 100 and INR 1,00,00,000."}
        if any(g.name.lower() == name.lower() for g in self.ledger.goals_for(pid)):
            return {"error": f"You already have a goal called '{name}'."}
        goal = self.ledger.add_goal(pid, name, target)
        return {"goal_id": goal.goal_id, "name": goal.name, "target": goal.target, "saved": goal.saved}

    def tool_prepare_goal_contribution(self, goal_id: str, amount: str,
                                       source_account_id: Optional[str] = None) -> dict[str, Any]:
        pid = self.principal_id
        goal = self.ledger.goals.get(goal_id)
        if not pid or not goal or goal.owner_user_id != pid:
            return {"error": f"Goal '{goal_id}' is not one of your goals."}
        try:
            amount_dec = Decimal(str(amount).replace(",", "").strip())
        except InvalidOperation:
            return {"error": f"Amount '{amount}' is not a valid number."}
        accounts, _, _ = self._view()
        savings = next((a for a in accounts if a.account_type == AccountType.SAVINGS
                        and a.status == AccountStatus.ACTIVE), None)
        if savings is None:
            return {"error": "You need an active savings account to hold goal savings."}
        source = source_account_id or self._default_source(accounts)
        if not source or source == savings.account_id:
            return {"error": "Choose a source account other than your savings account."}
        label = f"your savings account ({savings.account_id}) for goal '{goal.name}'"
        err = self._grounded([goal.goal_id, *name_terms(goal.name)], label, amount=amount_dec)
        if err:
            return {"error": err}
        ledger, now = self.ledger, self._now
        return self._stage(source, amount_dec, label, destination_account_id=savings.account_id,
                           kind="goal_contribution", verb="Save",
                           on_success=lambda tx_id: ledger.record_goal_contribution(goal_id, amount_dec, tx_id, now()))

    # ------------------------------------------------------------------ cards / sentinel actions
    def tool_stop_subscription(self, merchant_id: str) -> dict[str, Any]:
        pid = self.principal_id or ""
        subs = {s["merchant_id"]: s for s in self.tool_list_subscriptions()["subscriptions"]}
        if merchant_id not in subs:
            return {"error": f"'{merchant_id}' is not one of your recurring charges."}
        self.ledger.stopped_for(pid).add(merchant_id)
        return {"merchant_id": merchant_id, "name": subs[merchant_id]["name"], "status": "STOPPED",
                "note": "Future recurring charges from this merchant will be declined on your cards."}

    def tool_raise_dispute(self, transaction_id: str, reason: str) -> dict[str, Any]:
        pid = self.principal_id or ""
        accounts, txs, _ = self._view()
        own = {a.account_id for a in accounts}
        tx = next((t for t in txs if t.transaction_id == transaction_id), None)
        if tx is None:
            return {"error": f"Transaction '{transaction_id}' was not found on your accounts."}
        if tx.source_account_id not in own:
            return {"error": "Only outgoing payments from your accounts can be disputed."}
        name, _ = self.ledger.describe_counterparty(tx.destination_account_id)
        d = self.ledger.open_dispute(pid, transaction_id, tx.amount, name, reason or "Customer dispute", self._now())
        return {"dispute_id": d.dispute_id, "transaction_id": transaction_id, "amount": d.amount,
                "counterparty": name, "status": d.status, "source_account_id": tx.source_account_id,
                "note": "The fraud operations team reviews disputes; any refund is decided by them, not by EVA."}
