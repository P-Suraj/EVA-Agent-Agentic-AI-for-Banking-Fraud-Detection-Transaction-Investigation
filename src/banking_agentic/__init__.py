"""
Phase 5: agentic capabilities on top of EVA.

Proactive, multi-specialist banking assistance (financial coaching, cash-flow forecasting,
bill pay, savings goals, subscription control, anomaly detection and disputes), built so that
the Phase 1-4 guarantees still hold: every rupee moves through the fraud-aware execution
gate, after the customer confirms, with an OTP when the gate asks for one.
"""

from banking_agentic.insights import InsightEngine, inr
from banking_agentic.ledger import AgenticLedger, SalaryProfile
from banking_agentic.models import Alert, Bill, Dispute, Goal, Merchant
from banking_agentic.specialists import SPECIALISTS, specialist_for

__all__ = [
    "AgenticLedger",
    "SalaryProfile",
    "InsightEngine",
    "inr",
    "Alert",
    "Bill",
    "Dispute",
    "Goal",
    "Merchant",
    "SPECIALISTS",
    "specialist_for",
]
