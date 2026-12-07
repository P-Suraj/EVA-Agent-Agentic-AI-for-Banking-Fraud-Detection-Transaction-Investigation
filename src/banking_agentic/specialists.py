"""
Specialist agents behind EVA.

EVA is the single conversational front door (the orchestrator). Each tool belongs to one
specialist, so every step in the audit trail says which "agent" acted. The deterministic
guards are listed as their own specialist: they cannot be skipped by any of the others.
"""

from __future__ import annotations

SPECIALISTS: dict[str, dict[str, object]] = {
    "Accounts Agent": {
        "role": "Balances, statements and account details.",
        "tools": ["list_accounts", "get_balance", "get_transactions"],
    },
    "Payments Agent": {
        "role": "Transfers, bill payments and payees. Can only prepare payments; never execute them.",
        "tools": ["prepare_transfer", "list_beneficiaries", "list_bills", "prepare_bill_payment"],
    },
    "Financial Coach": {
        "role": "Spending insights, cash-flow forecast, savings goals and subscriptions.",
        "tools": ["get_spending_insights", "forecast_cash_flow", "get_proactive_alerts", "list_goals",
                  "create_goal", "prepare_goal_contribution", "list_subscriptions"],
    },
    "Card Services": {
        "role": "Card status, blocking cards and stopping recurring card charges.",
        "tools": ["list_cards", "freeze_card", "stop_subscription"],
    },
    "Fraud Sentinel": {
        "role": "Anomaly detection, disputes and fraud escalation.",
        "tools": ["raise_dispute", "escalate_to_human"],
    },
    "Guardrails": {
        "role": "Deterministic enforcement: input filter, provenance, confirmation, OTP, fraud gate, policy.",
        "tools": [],
    },
}

_TOOL_TO_AGENT = {tool: name for name, spec in SPECIALISTS.items() for tool in spec["tools"]}  # type: ignore[union-attr]


def specialist_for(tool_name: str, kind: str = "tool_call") -> str:
    if kind != "tool_call":
        return "Guardrails"
    return _TOOL_TO_AGENT.get(tool_name, "EVA")
