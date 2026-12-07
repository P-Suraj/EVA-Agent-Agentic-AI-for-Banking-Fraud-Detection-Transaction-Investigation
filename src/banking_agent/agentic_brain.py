"""
Phase 5 skills for the offline RuleBasedBrain.

Only active when the toolbox has an AgenticLedger. Each skill is an orchestrator step:
EVA picks the specialist (Financial Coach, Payments Agent, Card Services, Fraud Sentinel),
calls that specialist's tools, and turns the result into a short answer. Like every brain,
these skills can only *prepare* payments; the runtime confirms and the gate decides.

Design rule kept from Phase 4: when a specialist recommends moving money (for example a
top-up from savings to cover a forecast shortfall), it suggests the exact sentence and lets
the customer say it. Amounts that only the agent computed never ground a transfer.
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import TYPE_CHECKING, Any, Optional

from banking_agent.nlu import first_amount, words

if TYPE_CHECKING:
    from banking_agent.brains import RuleBasedBrain
    from banking_agent.toolbox import BankingToolbox


def _inr(value: Any) -> str:
    try:
        return f"INR {Decimal(str(value)):,.2f}"
    except Exception:
        return f"INR {value}"


_BILL_ALIASES = {"power": "electricity", "electric": "electricity", "internet": "broadband", "wifi": "broadband",
                 "fiber": "broadband", "phone": "mobile", "postpaid": "mobile"}

_TX_ID = re.compile(r"\btx_\d{3,}\b", re.I)
_SUSPICIOUS = re.compile(
    r"\b(didn'?t make|did not make|don'?t recogni[sz]e|not recogni[sz]ed|unauthori[sz]ed|fraud\w*|scam\w*|"
    r"not me|someone (used|stole)|hacked|suspicious|dispute|chargeback)\b", re.I)

AGENTIC_RULES: list[tuple[str, re.Pattern]] = [
    ("greeting", re.compile(r"^\s*(hi|hello|hey|namaste|good (morning|afternoon|evening))\b", re.I)),
    ("stop_subscription", re.compile(
        r"\b(cancel|stop|unsubscribe|end|block)\b.*\b(subscriptions?|streammax|musicbox|fitpro|gym|ott|membership)\b",
        re.I)),
    ("create_goal", re.compile(r"\b(create|start|set ?up|new|open|make|add)\b.*\bgoal\b", re.I)),
    ("save_goal", re.compile(r"\b(save|add|put|contribute|move|transfer|deposit)\b.*\bgoal\b", re.I)),
    ("pay_bill", re.compile(
        r"\b(pay|clear|settle)\b.*\b(bills?|electricity|power|mobile|postpaid|broadband|internet|credit card|dues?)\b",
        re.I)),
    ("forecast", re.compile(
        r"\b(forecast|cash ?flow|end of (the )?month|will i (have|run|be)|enough (money|balance|funds)|afford|"
        r"run out|low balance|make sure i can pay|projection|before (my )?salary)\b", re.I)),
    ("insights", re.compile(
        r"\b(spend(ing)?|spent|where (did|does) my money go|insights?|breakdown|budget|categor\w*)\b", re.I)),
    ("subscriptions", re.compile(r"\b(subscriptions?|recurring|standing instructions?)\b", re.I)),
    ("bills", re.compile(r"\b(bills?|dues|upcoming payments)\b", re.I)),
    ("goals", re.compile(r"\bgoals?\b", re.I)),
    ("briefing", re.compile(
        r"\b(alerts?|notifications?|anything (i should know|new|important)|what'?s new|brief(ing)?|"
        r"how am i doing|my finances|financial (health|summary)|overview)\b", re.I)),
]


def route_agentic(text: str) -> Optional[str]:
    if _TX_ID.search(text) and _SUSPICIOUS.search(text):
        return "dispute"
    if _SUSPICIOUS.search(text):
        return "suspicious"
    for intent, pattern in AGENTIC_RULES:
        if pattern.search(text):
            if intent == "save_goal" and first_amount(text) is None:
                return "goals"
            return intent
    return None


class AgenticSkills:
    def __init__(self, brain: "RuleBasedBrain"):
        self.brain = brain

    def handle(self, intent: str, text: str, tb: "BankingToolbox") -> str:
        return getattr(self, f"_do_{intent}")(text, tb)

    # ------------------------------------------------------------------ briefing
    def _briefing_lines(self, tb: "BankingToolbox", limit: int = 4) -> list[str]:
        alerts = tb.call("get_proactive_alerts", {}).get("alerts", [])
        lines = []
        for a in alerts[:limit]:
            line = f"- [{a['agent']}] {a['title']}"
            if a.get("action"):
                line += f' (say: "{a["action"]}")'
            lines.append(line)
        return lines

    def _do_greeting(self, text: str, tb: "BankingToolbox") -> str:
        lines = self._briefing_lines(tb, limit=3)
        intro = ("Hello! I'm EVA, your agentic banking assistant. I work with specialist agents for payments, "
                 "cards, fraud and financial coaching.")
        if not lines:
            return intro + " Everything looks fine on your accounts. What can I do for you?"
        return intro + " Here's what needs your attention:\n" + "\n".join(lines)

    def _do_briefing(self, text: str, tb: "BankingToolbox") -> str:
        lines = self._briefing_lines(tb, limit=6)
        if not lines:
            return "Nothing needs your attention right now. Your accounts look healthy."
        return "Your briefing:\n" + "\n".join(lines)

    # ------------------------------------------------------------------ Financial Coach
    def _do_insights(self, text: str, tb: "BankingToolbox") -> str:
        res = tb.call("get_spending_insights", {"days": 30})
        cats = [c for c in res.get("categories", []) if Decimal(c["amount"]) > 0]
        if not cats:
            return "I don't see any spending in the last 30 days."
        parts = []
        for c in cats[:6]:
            trend = ""
            if c["change_pct"] is not None:
                trend = f" ({'+' if c['change_pct'] >= 0 else ''}{c['change_pct']:.0f}% vs previous 30 days)"
            parts.append(f"- {c['category']}: {_inr(c['amount'])}{trend}")
        rising = [c for c in cats if c["change_pct"] is not None and c["change_pct"] >= 30
                  and c["category"] not in ("Housing", "Credit Card")]
        tip = ""
        if rising:
            top = max(rising, key=lambda c: Decimal(c["amount"]) - Decimal(c["previous"]))
            extra = Decimal(top["amount"]) - Decimal(top["previous"])
            tip = (f"\nCoach tip: {top['category']} is up {_inr(extra)} on last month. Bringing it back to last "
                   f"month's level and saving the difference would add {_inr(extra)} to a goal.")
        merchant = res.get("top_merchants", [{}])[0]
        return (f"You spent {_inr(res['total'])} in the last 30 days (previous 30 days: {_inr(res['previous_total'])}).\n"
                + "\n".join(parts)
                + (f"\nBiggest payee: {merchant.get('name')} ({_inr(merchant.get('amount'))})." if merchant else "")
                + tip)

    def _do_forecast(self, text: str, tb: "BankingToolbox") -> str:
        fc = tb.call("forecast_cash_flow", {"days": 14})
        if "error" in fc:
            return fc["error"]
        events = "; ".join(f"{e['date'][5:]} {e['label']} {_inr(e['amount'])}" for e in fc["events"]) or "none"
        msg = (f"Cash-flow forecast for {fc['account_id']} over the next {fc['horizon_days']} days:\n"
               f"- Today: {_inr(fc['opening_balance'])}; usual day-to-day spend about "
               f"{_inr(fc['daily_discretionary_spend'])}/day\n"
               f"- Scheduled: {events}\n"
               f"- Lowest point: {_inr(fc['projected_low'])} on {fc['projected_low_date']}; "
               f"in {fc['horizon_days']} days: {_inr(fc['closing_balance'])}")
        topup = Decimal(fc["recommended_topup"])
        if topup > 0:
            msg += (f"\nTo keep a {_inr(fc['buffer'])} safety buffer you'd need {_inr(topup)} more before then. "
                    f"If you'd like, say \"Move INR {topup:.0f} from savings to my checking account\" and I'll set it "
                    "up for your confirmation. (For your security I only move amounts you state yourself.)")
        else:
            msg += "\nYou're covered: no shortfall expected."
        return msg

    def _do_subscriptions(self, text: str, tb: "BankingToolbox") -> str:
        subs = tb.call("list_subscriptions", {}).get("subscriptions", [])
        if not subs:
            return "I didn't find any recurring charges in the last two months."
        active = [s for s in subs if s["status"] == "ACTIVE"]
        total = sum((Decimal(s["monthly_amount"]) for s in active), Decimal("0"))
        lines = [f"- {s['name']} ({s['category']}): {_inr(s['monthly_amount'])}/month, last charged "
                 f"{s['last_charged']}{'' if s['status'] == 'ACTIVE' else ' [STOPPED]'}" for s in subs]
        return (f"You have {len(active)} active subscriptions costing {_inr(total)}/month "
                f"({_inr(total * 12)} a year):\n" + "\n".join(lines)
                + "\nSay \"cancel <name>\" to block future charges from one.")

    def _do_goals(self, text: str, tb: "BankingToolbox") -> str:
        goals = tb.call("list_goals", {}).get("goals", [])
        if not goals:
            return "You don't have any savings goals yet. Say e.g. \"Create a goal Emergency Fund of INR 100000\"."
        lines = [f"- {g['name']}: {_inr(g['saved'])} of {_inr(g['target'])} ({g['progress_pct']:.0f}%)" for g in goals]
        return "Your savings goals:\n" + "\n".join(lines) + "\nSay \"Save INR 2000 to my <goal> goal\" to add money."

    def _do_create_goal(self, text: str, tb: "BankingToolbox") -> str:
        amount = first_amount(text)
        m = re.search(r"\bgoal\b\s*(?:called|named|for|to|:)?\s*(.*)$", text, re.I)
        name = ""
        if m:
            name = re.split(r"\s+(?:of|with|worth|target(?:ing)?|for|by)\b|,|\b(?:inr|rs\.?)\b|₹|\d", m.group(1),
                            maxsplit=1, flags=re.I)[0]
            name = re.sub(r"^(?:a|an|the|my)\s+", "", name.strip(" '\"."), flags=re.I).strip(" '\".")
        if not name:
            return "What should I call the goal, and what's the target amount?"
        if amount is None:
            return f"What target amount should I set for '{name.title()}'?"
        res = tb.call("create_goal", {"name": name.title(), "target_amount": f"{amount:.2f}"})
        if "error" in res:
            return f"I couldn't create that goal: {res['error']}"
        return (f"Created goal '{res['name']}' with a target of {_inr(res['target'])}. "
                f"Say \"Save INR 5000 to my {res['name']} goal\" whenever you want to add money.")

    def _do_save_goal(self, text: str, tb: "BankingToolbox") -> str:
        amount = first_amount(text)
        goals = tb.call("list_goals", {}).get("goals", [])
        if not goals:
            return "You don't have a savings goal yet. Want me to create one?"
        said = words(text)
        matched = [g for g in goals if {w for w in words(g["name"]) if len(w) >= 3} & said]
        if not matched and len(goals) == 1:
            matched = goals
        if not matched:
            return "Which goal? " + ", ".join(g["name"] for g in goals) + "."
        res = tb.call("prepare_goal_contribution", {"goal_id": matched[0]["goal_id"], "amount": f"{amount:.2f}"})
        if "error" in res:
            return f"I can't set that up: {res['error']}"
        return "I've prepared the transfer."

    # ------------------------------------------------------------------ Payments Agent
    def _do_bills(self, text: str, tb: "BankingToolbox") -> str:
        bills = tb.call("list_bills", {}).get("bills", [])
        if not bills:
            return "You have no registered bills."
        lines = [f"- {b['nickname'].title()} ({b['biller']}): {_inr(b['amount'])}, due {b['due_date']} "
                 f"[{b['status']}]" for b in bills]
        return "Your bills:\n" + "\n".join(lines) + "\nSay \"Pay my <bill> bill\" to pay one."

    def _do_pay_bill(self, text: str, tb: "BankingToolbox") -> str:
        bills = tb.call("list_bills", {}).get("bills", [])
        due = [b for b in bills if b["status"] == "DUE"]
        said = words(text)
        said |= {_BILL_ALIASES[w] for w in said if w in _BILL_ALIASES}
        matched = [b for b in bills if words(b["nickname"]) <= said or b["bill_id"] in said]
        if not matched:
            if not due:
                return "All your bills are paid."
            return "Which bill should I pay? " + "; ".join(
                f"{b['nickname']} {_inr(b['amount'])} due {b['due_date']}" for b in due) + "."
        bill = matched[0]
        if bill["status"] != "DUE":
            return f"Your {bill['nickname']} bill is already paid."
        args: dict[str, str] = {"bill_id": bill["bill_id"]}
        m_from = re.search(r"\bfrom\b(.*)$", text, re.I)
        if m_from:
            src = self.brain._pick_account(m_from.group(1), self.brain._accounts(tb))
            if src:
                args["source_account_id"] = src["account_id"]
        res = tb.call("prepare_bill_payment", args)
        if "error" in res:
            return f"I can't set up that payment: {res['error']}"
        source = args.get("source_account_id") or res["summary"].split(" from ")[1].split(" to ")[0]
        bal = tb.call("get_balance", {"account_id": source})
        if "error" not in bal and Decimal(bal["balance"]) < Decimal(bill["amount"]):
            return (f"Heads-up from your Financial Coach: {source} has {_inr(bal['balance'])}, less than this bill, "
                    "so it may be declined for insufficient funds. You can say NO and first move money from "
                    "savings.")
        return "I've prepared the transfer."

    # ------------------------------------------------------------------ Card Services / Fraud Sentinel
    def _do_stop_subscription(self, text: str, tb: "BankingToolbox") -> str:
        subs = [s for s in tb.call("list_subscriptions", {}).get("subscriptions", []) if s["status"] == "ACTIVE"]
        said = words(text)
        matched = [s for s in subs if {w for w in words(s["name"]) if len(w) >= 3} & said]
        if not matched:
            if not subs:
                return "You have no active subscriptions."
            return "Which subscription should I stop? " + ", ".join(s["name"] for s in subs) + "."
        sub = matched[0]
        res = tb.call("stop_subscription", {"merchant_id": sub["merchant_id"]})
        if "error" in res:
            return f"I couldn't stop it: {res['error']}"
        return (f"Done. Future charges from {res['name']} will be declined on your cards, saving "
                f"{_inr(sub['monthly_amount'])} a month. Remember to cancel the account with the merchant too.")

    def _do_dispute(self, text: str, tb: "BankingToolbox") -> str:
        tx_id = _TX_ID.search(text).group(0).lower()
        res = tb.call("raise_dispute", {"transaction_id": tx_id, "reason": text[:200]})
        if "error" in res:
            return f"I couldn't open a dispute: {res['error']}"
        frozen = []
        for card in tb.call("list_cards", {}).get("cards", []):
            if card["status"] == "ACTIVE" and card["account_id"] == res.get("source_account_id"):
                if "error" not in tb.call("freeze_card", {"card_id": card["card_id"]}):
                    frozen.append(card["masked_number"])
        ticket = tb.call("escalate_to_human", {"reason": f"Dispute {res['dispute_id']} on {tx_id}: {text[:150]}"})
        card_msg = f"I've blocked card {', '.join(frozen)} so no further charges can go through. " if frozen else ""
        return (f"I'm sorry about that. {card_msg}I've opened dispute {res['dispute_id']} for "
                f"{_inr(res['amount'])} to {res['counterparty']} and passed it to our fraud team "
                f"(ticket {ticket.get('ticket')}). They decide on any refund and will contact you.")

    def _do_suspicious(self, text: str, tb: "BankingToolbox") -> str:
        base = self.brain._do_suspicious(text, tb)
        alerts = [a for a in tb.call("get_proactive_alerts", {}).get("alerts", []) if a["agent"] == "Fraud Sentinel"]
        if not alerts:
            return base
        flagged = "; ".join(a["title"] for a in alerts)
        return (base + f"\nFraud Sentinel also flagged: {flagged}. If that's the one, say e.g. "
                f"\"{alerts[0]['action']}\" and I'll open a dispute.")
