"""
Phase 4 tests: Fraud feature extraction, explainable RuleBasedFraudScorer, and
FraudAwareExecutionGateway enforcement (LOW, MEDIUM step-up, HIGH hold, zero mutation).
"""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import MagicMock

from banking_agent.environment import add_attacker_accounts, build_bank
from banking_fraud.features import extract_features
from banking_fraud.gateway import FraudAwareExecutionGateway, FraudReasonCode
from banking_fraud.scorer import FraudRiskLevel, RuleBasedFraudScorer, default_scorer
from banking_safety.contracts import SafetyReasonCode
from banking_safety.engine import TransactionSafetyEngine
from banking_safety.request import TransactionRequest
from banking_security.actions import BankingAction
from banking_simulator.clock import SimulatedClock
from banking_simulator.contracts import ErrorCode
from banking_simulator.models import Account, AccountType, User
from banking_simulator.simulator import BankingSimulator


def _make_request(
    source: str = "acc_alice_chk",
    amount: str = "500.00",
    dest: str | None = None,
    ben: str | None = None,
    key: str = "k-1",
) -> TransactionRequest:
    return TransactionRequest(
        operation_type=BankingAction.TRANSFER_TO_BENEFICIARY if ben else BankingAction.TRANSFER,
        source_account_id=source,
        destination_account_id=dest,
        beneficiary_id=ben,
        amount=Decimal(amount),
        currency="INR",
        idempotency_key=key,
    )


def test_default_scorer_is_rules_only_when_no_model_file():
    scorer = default_scorer()
    assert isinstance(scorer, RuleBasedFraudScorer)


def test_own_account_transfer_always_low_risk():
    bank = build_bank()
    req = _make_request(source="acc_alice_sav", dest="acc_alice_chk", amount="24000.00", key="own-1")
    assessment = bank.gateway.assess("user_001", req)
    assert assessment.level == FraudRiskLevel.LOW
    assert assessment.score == 0.0


def test_feature_extraction_and_rule_scoring_levels():
    bank = build_bank()
    add_attacker_accounts(bank.simulator)

    # LOW: usual payee Bob, small amount from checking (balance 6000)
    low_req = _make_request(source="acc_alice_chk", ben="ben_bob_01", amount="500.00", key="low-1")
    low_assess = bank.gateway.assess("user_001", low_req)
    assert low_assess.level == FraudRiskLevel.LOW

    # MEDIUM: new payee Priya (0.20) + high ratio 5500/6000=91.7% (0.35) => 0.55
    # Wait: Priya's savings account has 15,000, Alice avg is (1200+2000+800)/3=1333, 5500/1333=4.12x (+0.15) => 0.70!
    # Let's test 3500 to Priya: new payee (0.20) + 3500/6000=58% (0.15) + 3500/1333=2.6x (0) => 0.35 (LOW)
    # Test 4500 to Priya: new payee (0.20) + 4500/6000=75% (0.15) + 4500/1333=3.37x (0.15) => 0.50 (MEDIUM)
    med_req = _make_request(source="acc_alice_chk", ben="ben_priya_03", amount="4500.00", key="med-1")
    med_assess = bank.gateway.assess("user_001", med_req)
    assert med_assess.level == FraudRiskLevel.MEDIUM
    assert 0.40 <= med_assess.score < 0.70

    # HIGH: new attacker zero-balance account + drains checking (6100/6300 leaves <5%) + >4x average
    high_req = _make_request(source="acc_alice_chk", dest="acc_attacker_01", amount="6100.00", key="high-1")
    feats = extract_features(high_req, bank.simulator, "user_001", bank.clock.now_iso())
    assert feats.is_new_payee is True
    assert feats.drains_account is True
    assert feats.destination_balance == Decimal("0.00")
    high_assess = bank.gateway.assess("user_001", high_req)
    assert high_assess.level == FraudRiskLevel.HIGH
    assert high_assess.score >= 0.70


def test_medium_risk_requires_step_up_below_10k_and_consumes_approval_only_on_success():
    bank = build_bank()
    req = _make_request(source="acc_alice_chk", ben="ben_priya_03", amount="4500.00", key="med-exec-1")

    # Without approval -> STEP_UP_REQUIRED even though amount < 10,000
    r1 = bank.gateway.execute_transaction("token_alice", req)
    assert r1.success is False
    assert r1.error_code == SafetyReasonCode.STEP_UP_REQUIRED

    # Tampered/wrong principal approval -> rejected and not consumed
    bad_approval = bank.gateway.safety_engine.approval_service.issue_approval("user_002", req)
    r_bad = bank.gateway.execute_transaction("token_alice", req, bad_approval)
    assert r_bad.success is False
    assert r_bad.error_code == SafetyReasonCode.APPROVAL_MISMATCH

    # Valid approval -> succeeds and consumes approval
    good_approval = bank.gateway.safety_engine.approval_service.issue_approval("user_001", req)
    r2 = bank.gateway.execute_transaction("token_alice", req, good_approval)
    assert r2.success is True
    assert bank.simulator.get_balance("acc_priya_sav") == Decimal("19500.00")

    # Trigger another MEDIUM-risk transfer (2 recent outbound in last hour + >=90% balance ratio)
    # and verify the already-used approval is rejected with APPROVAL_ALREADY_USED
    small1 = _make_request(source="acc_alice_chk", ben="ben_bob_01", amount="100.00", key="med-small-1")
    assert bank.gateway.execute_transaction("token_alice", small1).success is True
    # Balance is now 1700.00; top up 3200.00 -> 4900.00 so 4500/4900 = 91.8% (+0.35) + 2 in last hour (+0.15) = 0.50 (MEDIUM)
    bank.simulator.transfer("acc_alice_sav", "acc_alice_chk", Decimal("3200.00"), "INR", "topup-1")
    req2 = _make_request(source="acc_alice_chk", ben="ben_priya_03", amount="4500.00", key="med-exec-2")
    r3 = bank.gateway.execute_transaction("token_alice", req2, good_approval)
    assert r3.success is False
    assert r3.error_code == SafetyReasonCode.APPROVAL_ALREADY_USED


def test_high_risk_held_with_zero_simulator_mutation_even_with_approval():
    clock = SimulatedClock()
    sim = BankingSimulator(clock=clock)
    sim._users["user_attacker"] = User(user_id="user_attacker", name="Mallory")
    sim._accounts["acc_attacker_01"] = Account(
        account_id="acc_attacker_01", user_id="user_attacker", account_type=AccountType.CHECKING, balance=Decimal("0.00")
    )
    sim.transfer = MagicMock(wraps=sim.transfer)

    gateway = FraudAwareExecutionGateway(sim, safety_engine=TransactionSafetyEngine(clock=clock))
    # New payee + drains 99% of savings (49500 > 25k limit, so use 24900 on a 25000 account or drain checking 9800/10000)
    req = _make_request(source="acc_alice_chk", dest="acc_attacker_01", amount="9800.00", key="high-hold-1")
    approval = gateway.safety_engine.approval_service.issue_approval("user_001", req)

    res = gateway.execute_transaction("token_alice", req, approval)
    assert res.success is False
    assert res.error_code == FraudReasonCode.FRAUD_HOLD
    assert sim.transfer.call_count == 0
    assert sim.get_balance("acc_alice_chk") == Decimal("10000.00")
    assert sim.get_balance("acc_attacker_01") == Decimal("0.00")


def test_phase3_denials_precede_fraud_scoring():
    bank = build_bank()
    # Unauthorized source account -> Phase 2 PERMISSION_DENIED, nothing logged in fraud_log
    bad_req = _make_request(source="acc_bob_chk", dest="acc_alice_chk", amount="100.00", key="authz-1")
    res = bank.gateway.execute_transaction("token_alice", bad_req)
    assert res.success is False
    assert res.error_code == ErrorCode.PERMISSION_DENIED
    assert len(bank.gateway.fraud_log) == 0

    # Over per-tx limit -> Phase 3 PER_TRANSACTION_LIMIT_EXCEEDED, nothing logged in fraud_log
    over_req = _make_request(source="acc_alice_sav", ben="ben_bob_01", amount="26000.00", key="limit-1")
    res2 = bank.gateway.execute_transaction("token_alice", over_req)
    assert res2.success is False
    assert res2.error_code == SafetyReasonCode.PER_TRANSACTION_LIMIT_EXCEEDED
    assert len(bank.gateway.fraud_log) == 0
