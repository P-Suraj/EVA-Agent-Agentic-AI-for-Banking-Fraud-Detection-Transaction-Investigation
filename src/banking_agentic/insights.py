"""
Deterministic insight engine (the "Financial Coach" and "Fraud Sentinel" specialists).

Everything here is computed from authoritative records the caller already fetched through
the authorized gateway (the customer's own accounts and posted transactions), plus bank
metadata from the AgenticLedger. No model is involved, so every number an LLM repeats to the
customer can be traced back to code.
"""

from __future__ import annotations

import math
from dataclasses import asdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from statistics import median
from typing import Any, Iterable, Optional

from banking_agentic.ledger import AgenticLedger
from banking_agentic.models import Alert
from banking_simulator.models import Account, AccountStatus, AccountType, Transaction

DISCRETIONARY = {"Groceries", "Food & Dining", "Fuel & Transport", "Shopping"}
SPIKE_CATEGORIES = DISCRETIONARY | {"Entertainment", "Health & Fitness"}
LOW_BALANCE_BUFFER =Decimal("5000.00")
ANOMALY_LOOKBACK_DAYS = 7


def inr(value: Decimal | float | int | str) -> str:
    """Indian digit grouping: 1234567.5 -> ₹12,34,567.50"""
    d = Decimal(str(value)).quantize(Decimal("0.01"))
    sign = "-" if d < 0 else ""
    whole, frac = f"{abs(d):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        whole = ",".join(groups + [tail])
    return f"{sign}₹{whole}.{frac}"


def _ts(tx: Transaction) -> datetime:
    return datetime.fromisoformat(tx.timestamp)


class InsightEngine:
    def __init__(self, ledger: AgenticLedger):
        self.ledger = ledger

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _split(accounts: list[Account], transactions: Iterable[Transaction]):
        own = {a.account_id for a in accounts}
        unique = {tx.transaction_id: tx for tx in transactions}.values()
        outbound = [tx for tx in unique if tx.source_account_id in own and tx.destination_account_id not in own]
        inbound = [tx for tx in unique if tx.destination_account_id in own and tx.source_account_id not in own]
        return own, sorted(outbound, key=_ts), sorted(inbound, key=_ts)

    @staticmethod
    def primary_account(accounts: list[Account]) -> Optional[Account]:
        active = [a for a in accounts if a.status == AccountStatus.ACTIVE]
        for a in active:
            if a.account_type == AccountType.CHECKING:
                return a
        return active[0] if active else None

    # ------------------------------------------------------------------ spending
    def spending(self, accounts: list[Account], transactions: Iterable[Transaction], now_iso: str,
                 days: int = 30) -> dict[str, Any]:
        _, outbound, _ = self._split(accounts, transactions)
        now = datetime.fromisoformat(now_iso)
        cur_start, prev_start = now - timedelta(days=days), now - timedelta(days=2 * days)
        cur: dict[str, Decimal] = {}
        prev: dict[str, Decimal] = {}
        merchants: dict[str, Decimal] = {}
        for tx in outbound:
            name, cat = self.ledger.describe_counterparty(tx.destination_account_id)
            t = _ts(tx)
            if cur_start < t <= now:
                cur[cat] = cur.get(cat, Decimal("0")) + tx.amount
                merchants[name] = merchants.get(name, Decimal("0")) + tx.amount
            elif prev_start < t <= cur_start:
                prev[cat] = prev.get(cat, Decimal("0")) + tx.amount
        cats = []
        for cat in sorted(set(cur) | set(prev), key=lambda c: cur.get(c, Decimal("0")), reverse=True):
            c, p = cur.get(cat, Decimal("0")), prev.get(cat, Decimal("0"))
            change = float((c - p) / p * 100) if p > 0 else None
            cats.append({"category": cat, "amount": c, "previous": p,
                         "change_pct": round(change, 1) if change is not None else None})
        top = sorted(merchants.items(), key=lambda kv: kv[1], reverse=True)[:5]
        return {
            "period_days": days,
            "total": sum(cur.values(), Decimal("0")),
            "previous_total": sum(prev.values(), Decimal("0")),
            "categories": cats,
            "top_merchants": [{"name": n, "amount": a} for n, a in top],
        }

    # ------------------------------------------------------------------ subscriptions
    def subscriptions(self, owner_id: str, accounts: list[Account], transactions: Iterable[Transaction],
                      now_iso: str) -> list[dict[str, Any]]:
        _, outbound, _ = self._split(accounts, transactions)
        now = datetime.fromisoformat(now_iso)
        stopped = self.ledger.stopped_for(owner_id)
        found: dict[str, dict[str, Any]] = {}
        for tx in outbound:
            m = self.ledger.merchant_for_account(tx.destination_account_id)
            if not m or not m.recurring or _ts(tx) < now - timedelta(days=62):
                continue
            entry = found.setdefault(m.merchant_id, {"merchant_id": m.merchant_id, "name": m.name,
                                                     "category": m.category, "payments": 0})
            entry["payments"] += 1
            entry["monthly_amount"] = tx.amount
            entry["last_charged"] = tx.timestamp[:10]
        for entry in found.values():
            entry["status"] = "STOPPED" if entry["merchant_id"] in stopped else "ACTIVE"
        return sorted(found.values(), key=lambda e: e["monthly_amount"], reverse=True)

    # ------------------------------------------------------------------ anomalies (Fraud Sentinel)
    def anomalies(self, owner_id: str, accounts: list[Account], transactions: Iterable[Transaction],
                  now_iso: str) -> list[dict[str, Any]]:
        _, outbound, _ = self._split(accounts, transactions)
        now = datetime.fromisoformat(now_iso)
        disputed = {d.transaction_id for d in self.ledger.disputes_for(owner_id)}
        out = []
        for i, tx in enumerate(outbound):
            t = _ts(tx)
            if t < now - timedelta(days=ANOMALY_LOOKBACK_DAYS) or tx.transaction_id in disputed:
                continue
            earlier = outbound[:i]
            if any(e.destination_account_id == tx.destination_account_id for e in earlier):
                continue  # known counterparty
            if self.ledger.biller_for_account(tx.destination_account_id):
                continue
            reasons = ["First payment to this merchant"]
            typical = Decimal(str(median([e.amount for e in earlier]))) if earlier else None
            if typical and tx.amount >= typical * 3:
                reasons.append(f"{float(tx.amount / typical):.1f}x your typical payment")
            if 0 <= t.hour < 5:
                reasons.append(f"Made at {t.strftime('%H:%M')} (unusual hour)")
            if len(reasons) < 2:
                continue
            name, cat = self.ledger.describe_counterparty(tx.destination_account_id)
            out.append({"transaction_id": tx.transaction_id, "amount": tx.amount, "merchant": name,
                        "category": cat, "timestamp": tx.timestamp, "source_account_id": tx.source_account_id,
                        "reasons": reasons})
        return out

    # ------------------------------------------------------------------ cash-flow forecast
    def forecast(self, owner_id: str, accounts: list[Account], transactions: Iterable[Transaction],
                 now_iso: str, horizon_days: int = 14) -> dict[str, Any]:
        primary = self.primary_account(accounts)
        if primary is None:
            return {"error": "No active account to forecast."}
        _, outbound, _ = self._split(accounts, transactions)
        now = datetime.fromisoformat(now_iso)
        today = now.date()

        recent = [tx for tx in outbound if tx.source_account_id == primary.account_id
                  and now - timedelta(days=30) < _ts(tx) <= now]
        disc = sum((tx.amount for tx in recent
                    if self.ledger.describe_counterparty(tx.destination_account_id)[1] in DISCRETIONARY),
                   Decimal("0"))
        daily = (disc / 30).quantize(Decimal("0.01"))

        events: dict[date, list[tuple[str, Decimal]]] = {}
        for bill in self.ledger.bills_for(owner_id):
            if bill.status != "DUE":
                continue
            due = max(date.fromisoformat(bill.due_date), today)
            if (due - today).days <= horizon_days:
                events.setdefault(due, []).append((f"{bill.nickname} bill due", -bill.amount))
        sal = self.ledger.salaries.get(owner_id)
        if sal and sal.credited_to == primary.account_id:
            for d in range(1, horizon_days + 1):
                day = today + timedelta(days=d)
                if day.day == sal.day_of_month:
                    events.setdefault(day, []).append((f"Salary from {sal.employer}", sal.amount))

        bal = primary.balance
        low, low_day = bal, today
        timeline = []
        for d in range(0, horizon_days + 1):
            day = today + timedelta(days=d)
            if d > 0:
                bal -= daily
            for _, amt in events.get(day, []):
                bal += amt
            timeline.append({"date": day.isoformat(), "balance": bal.quantize(Decimal("0.01"))})
            if bal < low:
                low, low_day = bal, day

        gap = LOW_BALANCE_BUFFER - low
        topup = Decimal(math.ceil(gap / 1000) * 1000) if gap > 0 else Decimal("0")
        return {
            "account_id": primary.account_id,
            "horizon_days": horizon_days,
            "opening_balance": primary.balance,
            "daily_discretionary_spend": daily,
            "events": [{"date": d.isoformat(), "label": label, "amount": amt}
                       for d in sorted(events) for label, amt in events[d]],
            "projected_low": low.quantize(Decimal("0.01")),
            "projected_low_date": low_day.isoformat(),
            "closing_balance": bal.quantize(Decimal("0.01")),
            "buffer": LOW_BALANCE_BUFFER,
            "recommended_topup": topup,
            "timeline": timeline,
        }

    # ------------------------------------------------------------------ proactive briefing
    def alerts(self, owner_id: str, accounts: list[Account], transactions: list[Transaction], cards: list,
               now_iso: str) -> list[Alert]:
        today = datetime.fromisoformat(now_iso).date()
        alerts: list[Alert] = []

        for a in self.anomalies(owner_id, accounts, transactions, now_iso):
            alerts.append(Alert(
                alert_id=f"anomaly:{a['transaction_id']}", severity="critical", agent="Fraud Sentinel",
                title=f"Did you make this {inr(a['amount'])} payment to {a['merchant']}?",
                body="; ".join(a["reasons"]) + f". Reference {a['transaction_id']} on {a['timestamp'][:10]}.",
                action=f"I don't recognise transaction {a['transaction_id']}, please dispute it",
                action_label="Not me — block & dispute",
            ))

        fc = self.forecast(owner_id, accounts, transactions, now_iso)
        savings = next((a for a in accounts if a.account_type == AccountType.SAVINGS
                        and a.status == AccountStatus.ACTIVE), None)
        if "error" not in fc and fc["recommended_topup"] > 0:
            low_day = date.fromisoformat(fc["projected_low_date"]).strftime("%d %b")
            body = (f"Your current account could fall to {inr(fc['projected_low'])} on {low_day} "
                    f"after upcoming bills, before your next salary credit.")
            action = action_label = None
            if savings and savings.balance >= fc["recommended_topup"]:
                body += f" Moving {inr(fc['recommended_topup'])} from savings keeps a {inr(fc['buffer'])} buffer."
                action = f"Move INR {fc['recommended_topup']:.0f} from savings to my checking account"
                action_label = f"Move {inr(fc['recommended_topup'])} from savings"
            alerts.append(Alert(alert_id="forecast:shortfall",
                                severity="critical" if fc["projected_low"] < 0 else "warning",
                                agent="Financial Coach", title="Low balance ahead", body=body,
                                action=action, action_label=action_label))

        for bill in self.ledger.bills_for(owner_id):
            if bill.status != "DUE":
                continue
            days = (date.fromisoformat(bill.due_date) - today).days
            if days <= 5:
                when = "overdue" if days < 0 else ("due today" if days == 0 else f"due in {days} day(s)")
                alerts.append(Alert(
                    alert_id=f"bill:{bill.bill_id}", severity="warning", agent="Payments Agent",
                    title=f"{bill.nickname.title()} bill {inr(bill.amount)} {when}",
                    body=f"{bill.biller_name}, due {date.fromisoformat(bill.due_date).strftime('%d %b %Y')}.",
                    action=f"Pay my {bill.nickname} bill", action_label="Pay now",
                ))

        sp = self.spending(accounts, transactions, now_iso)
        for c in sp["categories"]:
            if c["category"] not in SPIKE_CATEGORIES:
                continue  # bills, rent and card repayments are obligations, not spending habits
            if c["change_pct"] is not None and c["change_pct"] >= 30 and c["amount"] - c["previous"] >= 1000:
                alerts.append(Alert(
                    alert_id=f"spend:{c['category']}", severity="info", agent="Financial Coach",
                    title=f"{c['category']} spending up {c['change_pct']:.0f}%",
                    body=f"{inr(c['amount'])} in the last 30 days vs {inr(c['previous'])} the 30 days before.",
                    action="Show my spending insights", action_label="See breakdown",
                ))

        subs = [s for s in self.subscriptions(owner_id, accounts, transactions, now_iso) if s["status"] == "ACTIVE"]
        if subs:
            total = sum((s["monthly_amount"] for s in subs), Decimal("0"))
            alerts.append(Alert(
                alert_id="subscriptions", severity="info", agent="Financial Coach",
                title=f"{len(subs)} active subscriptions cost {inr(total)}/month",
                body=", ".join(s["name"] for s in subs) + ".",
                action="Show my subscriptions", action_label="Review",
            ))

        for g in self.ledger.goals_for(owner_id):
            if g.saved < g.target:
                alerts.append(Alert(
                    alert_id=f"goal:{g.goal_id}", severity="info", agent="Financial Coach",
                    title=f"{g.name}: {g.progress:.0%} saved",
                    body=f"{inr(g.saved)} of {inr(g.target)}. {inr(g.target - g.saved)} to go.",
                    action=f"Save INR 2000 to my {g.name} goal", action_label=f"Add {inr(2000)}",
                ))

        for c in cards:
            if str(getattr(c, "status", "")) == "FROZEN":
                alerts.append(Alert(alert_id=f"card:{c.card_id}", severity="info", agent="Card Services",
                                    title=f"Card {c.card_number_masked} is blocked",
                                    body="No new payments can be made with it. A replacement can be requested."))

        order = {"critical": 0, "warning": 1, "info": 2}
        return sorted(alerts, key=lambda a: order.get(a.severity, 3))


def alert_dicts(alerts: list[Alert]) -> list[dict[str, Any]]:
    return [asdict(a) for a in alerts]
