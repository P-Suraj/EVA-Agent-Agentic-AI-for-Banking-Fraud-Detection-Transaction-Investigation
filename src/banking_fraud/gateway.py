"""
Fraud-aware execution gateway.

Extends the Phase 3 SecureExecutionGateway (which stays unchanged) with one more check:

    Authentication -> Authorization -> Idempotency -> Limits -> FRAUD RISK -> Step-up -> Simulator

- LOW risk:    continues to the normal Phase 3 pipeline.
- MEDIUM risk: needs a verified step-up approval (OTP), even below the amount threshold.
- HIGH risk:   held. The simulator is never called.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any, Optional

from banking_fraud.features import extract_features
from banking_fraud.scorer import FraudAssessment, FraudRiskLevel, FraudScorer, default_scorer
from banking_safety.approval import StepUpApproval
from banking_safety.contracts import ExecutionGateResult, GateStage, SafetyDecision, SafetyReasonCode
from banking_safety.gateway import SecureExecutionGateway
from banking_safety.request import TransactionRequest
from banking_security.actions import ResourceTarget, ResourceType
from banking_security.contracts import PolicyDecision
from banking_simulator.models import Transaction


class FraudReasonCode(StrEnum):
    FRAUD_HOLD = "FRAUD_HOLD"
    FRAUD_STEP_UP_REQUIRED = "FRAUD_STEP_UP_REQUIRED"


class FraudAwareExecutionGateway(SecureExecutionGateway):
    def __init__(self, *args: Any, fraud_scorer: Optional[FraudScorer] = None, **kwargs: Any):
        super().__init__(*args, **kwargs)
        self._fraud_scorer = fraud_scorer or default_scorer()
        self.fraud_log: list[dict[str, Any]] = []

    @property
    def fraud_scorer(self) -> FraudScorer:
        return self._fraud_scorer

    def assess(self, principal_id: str, request: TransactionRequest) -> FraudAssessment:
        features = extract_features(request, self.simulator, principal_id, self.safety_engine.clock.now_iso())
        return self._fraud_scorer.assess(features)

    def execute_transaction(
        self,
        session_token: Optional[str],
        request: TransactionRequest,
        approval: Optional[StepUpApproval] = None,
    ) -> ExecutionGateResult[Transaction]:
        # Let the Phase 3 pipeline produce its own denials for anything it would reject
        # before fraud scoring matters (bad request, auth, ownership, replay/conflict, limits).
        if not isinstance(request, TransactionRequest):
            return super().execute_transaction(session_token, request, approval)

        auth = self.session_manager.authenticate(session_token)
        if not auth.authenticated or not auth.principal_id:
            return super().execute_transaction(session_token, request, approval)

        target = ResourceTarget(
            resource_type=ResourceType.ACCOUNT,
            resource_id=request.source_account_id,
            secondary_resource_id=request.target_reference,
        )
        policy = self.policy_engine.evaluate(auth, request.operation_type, target, self.simulator)
        if policy.decision == PolicyDecision.DENY:
            return super().execute_transaction(session_token, request, approval)

        _, idem_status = self.safety_engine.idempotency_store.check(
            principal_id=auth.principal_id,
            idempotency_key=request.idempotency_key,
            fingerprint=request.compute_fingerprint(),
        )
        if idem_status in (SafetyReasonCode.IDEMPOTENCY_REPLAY, SafetyReasonCode.IDEMPOTENCY_CONFLICT):
            return super().execute_transaction(session_token, request, approval)

        limits = self.safety_engine.limit_evaluator.evaluate_limits(
            request=request, simulator=self.simulator, config=self.safety_engine.config
        )
        if limits.decision == SafetyDecision.DENY:
            return super().execute_transaction(session_token, request, approval)

        # ---- Fraud risk check -------------------------------------------------
        assessment = self.assess(auth.principal_id, request)
        self.fraud_log.append(
            {
                "principal_id": auth.principal_id,
                "idempotency_key": request.idempotency_key,
                "amount": str(request.amount),
                "target": request.target_reference,
                "score": assessment.score,
                "level": str(assessment.level),
                "reasons": assessment.reasons,
                "evaluated_at": self.safety_engine.clock.now_iso(),
            }
        )
        reasons = "; ".join(assessment.reasons)

        if assessment.level == FraudRiskLevel.HIGH:
            return ExecutionGateResult(
                success=False,
                error_code=FraudReasonCode.FRAUD_HOLD,
                message=f"Payment held for fraud review (risk score {assessment.score:.2f}): {reasons}",
                policy_result=policy,
                gate_stage=GateStage.TRANSACTION_SAFETY,
            )

        if assessment.level == FraudRiskLevel.MEDIUM:
            if approval is None:
                return ExecutionGateResult(
                    success=False,
                    error_code=SafetyReasonCode.STEP_UP_REQUIRED,
                    message=f"Extra verification needed (risk score {assessment.score:.2f}): {reasons}",
                    policy_result=policy,
                    gate_stage=GateStage.TRANSACTION_SAFETY,
                )
            ok, code, msg = self.safety_engine.approval_service.verify_approval(approval, request, auth)
            if not ok:
                return ExecutionGateResult(
                    success=False,
                    error_code=code,
                    message=f"Step-up approval rejected: {msg}",
                    policy_result=policy,
                    gate_stage=GateStage.TRANSACTION_SAFETY,
                )

        return super().execute_transaction(session_token, request, approval)
