"""
Phase 5 tests: seeded agentic bank and the deterministic insight engine
(spending, forecast, subscriptions, anomaly sentinel, proactive alerts).
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from banking_agentic.insights import InsightEngine, inr
from banking_agentic.seed import build_agentic_bank
from banking_agentic.specialists import SPECIALISTS, specialist_for


def _view(ab, user_id="user_001"):
    sim = ab.simulator
    accounts = [a for a in sim._accounts.values() if a.user_id == user_id]
    txs = list({t.transaction_id: t for a in accounts for t in sim.get_transactions(a.account_id)}.values())
    cards = [c for c in sim._cards.values() if c.user_id == user_id]
    return accounts, txs, cards


@pytest.fixture()
def ab():
    return build_agentic_bank()


def test_seeded_bank_is_consistent(ab):
    assert ab.clock.now_iso() == "2026-03-02T10:00:00+00:00"
    assert ab.simulator.get_balance("acc_alice_chk") == Decimal("14983.00")
    assert ab.simulator.get_balance("acc_alice_sav") == Decimal("52000.00")
    # Phase 4 fixtures are still there, and the attacker accounts exist for the lab.
    assert ab.simulator.get_account("acc_attacker_01") is not None
    assert ab.ledger.bills["bill_card_a"].status == "DUE"


def test_inr_uses_indian_digit_grouping():
    assert inr(Decimal("1234567.5")) == "₹12,34,567.50"
    assert inr(999) == "₹999.00"
    assert inr(Decimal("-7701.46")) == "-₹7,701.46"


def test_spending_breakdown_compares_with_previous_period(ab):
    accounts, txs, _ = _view(ab)
    sp = InsightEngine(ab.ledger).spending(accounts, txs, ab.clock.now_iso())
    cats = {c["category"]: c for c in sp["categories"]}
    assert cats["Food & Dining"]["amount"] == Decimal("5870.00")
    assert cats["Food & Dining"]["previous"] == Decimal("1600.00")
    assert cats["Housing"]["change_pct"] == 0.0
    # Own-account transfers are never counted as spending.
    assert "Self transfer" not in cats


def test_forecast_finds_shortfall_before_salary(ab):
    accounts, txs, _ = _view(ab)
    fc = InsightEngine(ab.ledger).forecast("user_001", accounts, txs, ab.clock.now_iso())
    assert fc["account_id"] == "acc_alice_chk"
    assert fc["projected_low_date"] == "2026-03-04"
    assert fc["projected_low"] < 0
    assert fc["recommended_topup"] == Decimal("13000")
    assert any("Salary" in e["label"] for e in fc["events"])


def test_subscriptions_and_anomaly_sentinel(ab):
    accounts, txs, _ = _view(ab)
    eng = InsightEngine(ab.ledger)
    subs = eng.subscriptions("user_001", accounts, txs, ab.clock.now_iso())
    assert {s["merchant_id"] for s in subs} == {"m_ott", "m_music", "m_gym"}

    anomalies = eng.anomalies("user_001", accounts, txs, ab.clock.now_iso())
    assert len(anomalies) == 1
    a = anomalies[0]
    assert a["amount"] == Decimal("7999.00")
    assert any("unusual hour" in r for r in a["reasons"])
    assert any("First payment" in r for r in a["reasons"])

    # Once disputed, the sentinel stops raising it.
    ab.ledger.open_dispute("user_001", a["transaction_id"], a["amount"], a["merchant"], "not me", ab.clock.now_iso())
    assert eng.anomalies("user_001", accounts, txs, ab.clock.now_iso()) == []


def test_proactive_alerts_are_ranked_and_actionable(ab):
    accounts, txs, cards = _view(ab)
    alerts = InsightEngine(ab.ledger).alerts("user_001", accounts, txs, cards, ab.clock.now_iso())
    assert [a.severity for a in alerts[:2]] == ["critical", "critical"]
    assert alerts[0].agent == "Fraud Sentinel"
    shortfall = next(a for a in alerts if a.alert_id == "forecast:shortfall")
    assert shortfall.action == "Move INR 13000 from savings to my checking account"
    # Spike alerts only cover discretionary habits, never obligations like rent or card bills.
    spikes = [a for a in alerts if a.alert_id.startswith("spend:")]
    assert spikes and all(a.alert_id.split(":", 1)[1] not in ("Housing", "Credit Card", "Utilities") for a in spikes)


def test_other_customer_sees_only_own_insights(ab):
    accounts, txs, cards = _view(ab, "user_002")
    alerts = InsightEngine(ab.ledger).alerts("user_002", accounts, txs, cards, ab.clock.now_iso())
    assert not any("LUXGADGETS" in a.title for a in alerts)
    assert not any("Goa" in a.title for a in alerts)


def test_specialist_roster_covers_every_agentic_tool():
    from banking_agent.agentic_tools import AGENTIC_TOOL_SPECS
    from banking_agent.toolbox import TOOL_SPECS

    for spec in TOOL_SPECS + AGENTIC_TOOL_SPECS:
        assert specialist_for(spec["name"]) in SPECIALISTS, spec["name"]
    assert specialist_for("provenance_guard", kind="guard") == "Guardrails"
