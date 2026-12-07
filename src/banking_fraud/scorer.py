"""
Fraud scorers.

- RuleBasedFraudScorer: transparent weighted rules; every point added has a stated reason.
- ModelFraudScorer: a gradient-boosted model trained on PaySim (see banking_fraud.train).
- HybridFraudScorer: takes the higher of the two, so the model can only add caution.
"""

from __future__ import annotations

import math
import pickle
from enum import StrEnum
from pathlib import Path
from typing import Optional, Protocol

from pydantic import BaseModel, ConfigDict, Field

from banking_fraud.features import TransactionFeatures


class FraudRiskLevel(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class FraudAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    score: float = Field(..., ge=0.0, le=1.0, description="Risk score in [0, 1]")
    level: FraudRiskLevel
    reasons: list[str] = Field(default_factory=list, description="Human-readable risk signals")
    scorer: str = Field(..., description="Which scorer produced this assessment")


class FraudScorer(Protocol):
    def assess(self, features: TransactionFeatures) -> FraudAssessment: ...


# Default thresholds: MEDIUM asks the customer for an OTP, HIGH holds the payment for review.
MEDIUM_THRESHOLD = 0.40
HIGH_THRESHOLD = 0.70


def level_for(score: float, medium: float = MEDIUM_THRESHOLD, high: float = HIGH_THRESHOLD) -> FraudRiskLevel:
    if score >= high:
        return FraudRiskLevel.HIGH
    if score >= medium:
        return FraudRiskLevel.MEDIUM
    return FraudRiskLevel.LOW


class RuleBasedFraudScorer:
    """Additive, explainable rules. Each rule adds risk points and a reason."""

    name = "rules"

    def __init__(self, medium_threshold: float = MEDIUM_THRESHOLD, high_threshold: float = HIGH_THRESHOLD):
        self.medium_threshold = medium_threshold
        self.high_threshold = high_threshold

    def assess(self, features: TransactionFeatures) -> FraudAssessment:
        if features.is_own_account:
            return FraudAssessment(
                score=0.0,
                level=FraudRiskLevel.LOW,
                reasons=["Transfer between the customer's own accounts"],
                scorer=self.name,
            )

        points = 0.0
        reasons: list[str] = []

        def add(weight: float, reason: str) -> None:
            nonlocal points
            points += weight
            reasons.append(f"{reason} (+{weight:.2f})")

        if features.is_new_payee:
            add(0.20, "First payment to this payee")
        if features.drains_account or features.balance_ratio >= 0.9:
            add(0.35, f"Sends {min(features.balance_ratio, 1.0):.0%} of the account balance")
        elif features.balance_ratio >= 0.5:
            add(0.15, f"Sends {features.balance_ratio:.0%} of the account balance")
        if features.amount_vs_average is not None:
            if features.amount_vs_average >= 5:
                add(0.25, f"{features.amount_vs_average:.1f}x the usual payment amount")
            elif features.amount_vs_average >= 3:
                add(0.15, f"{features.amount_vs_average:.1f}x the usual payment amount")
        if features.outbound_count_last_hour >= 2:
            add(0.15, f"{features.outbound_count_last_hour} payments already in the last hour")
        if features.destination_balance is not None and features.destination_balance == 0:
            add(0.15, "Destination account has a zero balance (common for mule accounts)")
        if features.amount >= 20000:
            add(0.10, "High-value payment")

        score = min(points, 1.0)
        return FraudAssessment(
            score=round(score, 4),
            level=level_for(score, self.medium_threshold, self.high_threshold),
            reasons=reasons or ["No risk signals"],
            scorer=self.name,
        )


def model_feature_vector(
    amount: float,
    source_balance: float,
    destination_balance: Optional[float],
) -> list[float]:
    """
    Feature vector shared by training (PaySim) and live scoring (simulator).

    Only uses fields that exist in both worlds: amount, the sender's balance before the
    transfer, and the receiver's balance before the transfer.
    """
    ratio = amount / source_balance if source_balance > 0 else 10.0
    dest = destination_balance if destination_balance is not None else -1.0
    return [
        math.log1p(amount),
        math.log1p(max(source_balance, 0.0)),
        min(ratio, 10.0),
        1.0 if source_balance - amount <= 0.05 * source_balance else 0.0,
        1.0 if dest == 0 else 0.0,
        math.log1p(max(dest, 0.0)),
    ]


MODEL_FEATURE_NAMES = [
    "log_amount",
    "log_source_balance",
    "amount_to_balance_ratio",
    "drains_account",
    "destination_balance_is_zero",
    "log_destination_balance",
]


class ModelFraudScorer:
    """Scores with a scikit-learn classifier saved by `python -m banking_fraud.train`."""

    name = "model"

    def __init__(self, model, medium_threshold: float = MEDIUM_THRESHOLD, high_threshold: float = HIGH_THRESHOLD):
        self._model = model
        self.medium_threshold = medium_threshold
        self.high_threshold = high_threshold

    @classmethod
    def load(cls, path: str | Path, **kwargs) -> "ModelFraudScorer":
        # Only load model files produced locally by banking_fraud.train (pickle runs code on load).
        with Path(path).open("rb") as f:
            bundle = pickle.load(f)
        return cls(bundle["model"], **kwargs)

    def score_vector(self, vector: list[float]) -> float:
        return float(self._model.predict_proba([vector])[0][1])

    def assess(self, features: TransactionFeatures) -> FraudAssessment:
        if features.is_own_account:
            return FraudAssessment(
                score=0.0, level=FraudRiskLevel.LOW, reasons=["Own-account transfer"], scorer=self.name
            )
        vector = model_feature_vector(
            float(features.amount),
            float(features.source_balance),
            float(features.destination_balance) if features.destination_balance is not None else None,
        )
        score = self.score_vector(vector)
        return FraudAssessment(
            score=round(score, 4),
            level=level_for(score, self.medium_threshold, self.high_threshold),
            reasons=[f"PaySim-trained model probability {score:.2f}"],
            scorer=self.name,
        )


class HybridFraudScorer:
    """Takes the riskier of the rule and model assessments."""

    name = "hybrid"

    def __init__(self, rules: RuleBasedFraudScorer, model: Optional[ModelFraudScorer] = None):
        self._rules = rules
        self._model = model

    def assess(self, features: TransactionFeatures) -> FraudAssessment:
        rule_res = self._rules.assess(features)
        if self._model is None:
            return rule_res
        model_res = self._model.assess(features)
        top = rule_res if rule_res.score >= model_res.score else model_res
        return FraudAssessment(
            score=top.score,
            level=top.level,
            reasons=rule_res.reasons + model_res.reasons,
            scorer=self.name,
        )


DEFAULT_MODEL_PATH = Path(__file__).resolve().parents[2] / "models" / "fraud_paysim.pkl"


def default_scorer() -> FraudScorer:
    """Rules, blended with the PaySim model when a trained model file is present."""
    rules = RuleBasedFraudScorer()
    if DEFAULT_MODEL_PATH.exists():
        try:
            return HybridFraudScorer(rules, ModelFraudScorer.load(DEFAULT_MODEL_PATH))
        except Exception:
            return rules
    return rules
