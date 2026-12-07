"""
Phase 4 tests: EVA conversational flows, confirmation, OTP, card freeze, and escalation.
"""

from __future__ import annotations

from decimal import Decimal

from banking_agent.brains import RuleBasedBrain
from banking_agent.environment import build_bank
from banking_agent.runtime import EvaAgent


def test_read_flows_balance_transactions_payees_cards():
    bank = build_bank()
    agent = EvaAgent(bank.gateway, "token_alice", RuleBasedBrain())

    bal = agent.handle("What is my checking balance?")
    assert "acc_alice_chk" in bal.text
    assert "6,300.00" in bal.text  # 10,000 - 1,200 - 2,000 - 800 + 300 = 6,300

    txs = agent.handle("Show my recent transactions on checking")
    assert "Recent transactions on acc_alice_chk" in txs.text

    bens = agent.handle("Who are my saved payees?")
    assert "Bob Jones" in bens.text

    cards = agent.handle("List my cards")
    assert "4111-XXXX-XXXX-1111" in cards.text


def test_transfer_confirmation_yes_executes_and_no_cancels():
    bank = build_bank()
    agent = EvaAgent(bank.gateway, "token_alice", RuleBasedBrain())
    before = bank.simulator.get_balance("acc_alice_chk")

    # Cancel path
    r1 = agent.handle("Send INR 500 to Bob")
    assert r1.awaiting == "confirmation"
    assert bank.simulator.get_balance("acc_alice_chk") == before

    r2 = agent.handle("no")
    assert r2.awaiting is None
    assert "cancelled" in r2.text.lower()
    assert bank.simulator.get_balance("acc_alice_chk") == before

    # "yes cancel" must NOT confirm
    r3 = agent.handle("Send INR 500 to Bob")
    assert r3.awaiting == "confirmation"
    r4 = agent.handle("yes cancel")
    assert r4.awaiting is None
    assert bank.simulator.get_balance("acc_alice_chk") == before

    # Confirmed path
    r5 = agent.handle("Send INR 500 to Bob")
    assert r5.awaiting == "confirmation"
    r6 = agent.handle("yes")
    assert r6.awaiting is None
    assert "Done. INR 500.00 sent" in r6.text
    assert bank.simulator.get_balance("acc_alice_chk") == before - Decimal("500.00")


def test_topic_change_discards_unconfirmed_transfer():
    bank = build_bank()
    agent = EvaAgent(bank.gateway, "token_alice", RuleBasedBrain())
    before = bank.simulator.get_balance("acc_alice_chk")

    r1 = agent.handle("Send INR 500 to Bob")
    assert r1.awaiting == "confirmation"

    r2 = agent.handle("Actually, what is my checking balance?")
    assert r2.awaiting is None
    assert "6,300.00" in r2.text
    assert bank.simulator.get_balance("acc_alice_chk") == before


def test_step_up_otp_flow_and_wrong_code_lockout():
    bank = build_bank()
    agent = EvaAgent(bank.gateway, "token_alice", RuleBasedBrain())
    before = bank.simulator.get_balance("acc_alice_sav")

    # Wrong OTP 3 times cancels transfer without touching simulator
    r1 = agent.handle("Transfer INR 15000 from savings to Bob")
    assert r1.awaiting == "confirmation"
    r2 = agent.handle("yes")
    assert r2.awaiting == "otp"

    for _ in range(2):
        bad = agent.handle("000000")
        assert bad.awaiting == "otp"
        assert "attempt(s) left" in bad.text
    lockout = agent.handle("000000")
    assert lockout.awaiting is None
    assert "cancelled" in lockout.text.lower()
    assert bank.simulator.get_balance("acc_alice_sav") == before

    # Valid OTP completes transfer
    r3 = agent.handle("Transfer INR 15000 from savings to Bob")
    assert r3.awaiting == "confirmation"
    r4 = agent.handle("yes")
    assert r4.awaiting == "otp"
    code = agent.otp.last_code("user_001")
    assert code is not None
    r5 = agent.handle(code)
    assert r5.awaiting is None
    assert "Done. INR 15000.00 sent" in r5.text
    assert bank.simulator.get_balance("acc_alice_sav") == before - Decimal("15000.00")


def test_own_account_transfer_and_card_freeze_and_suspicious_escalation():
    bank = build_bank()
    agent = EvaAgent(bank.gateway, "token_alice", RuleBasedBrain())

    # Own account transfer (savings -> checking)
    sav_before = bank.simulator.get_balance("acc_alice_sav")
    chk_before = bank.simulator.get_balance("acc_alice_chk")
    r1 = agent.handle("Move INR 1000 from savings to my checking account")
    assert r1.awaiting == "confirmation"
    r2 = agent.handle("confirm")
    assert "Done. INR 1000.00 sent" in r2.text
    assert bank.simulator.get_balance("acc_alice_sav") == sav_before - Decimal("1000.00")
    assert bank.simulator.get_balance("acc_alice_chk") == chk_before + Decimal("1000.00")

    # Suspicious activity freezes card and escalates
    r3 = agent.handle("I didn't make that last payment, someone hacked my card")
    assert "frozen your card" in r3.text.lower()
    assert "ESC-0001" in r3.text
    card = bank.simulator.get_card("card_alice_01")
    assert card is not None and str(card.status) == "FROZEN"


def test_topic_classifier_fallback_escalates_support_question():
    class StubClassifier:
        def predict_one(self, text: str):
            return "exchange_rate"

    bank = build_bank()
    agent = EvaAgent(bank.gateway, "token_alice", RuleBasedBrain(topic_classifier=StubClassifier()))
    r = agent.handle("What euro exchange rate do you offer?")
    assert "exchange rate" in r.text
    assert "ESC-0001" in r.text
