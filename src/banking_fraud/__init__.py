"""
Phase 4: Fraud risk scoring for the transaction gate.

The fraud layer scores every money-moving request before it reaches the simulator.
Scores are produced by deterministic code (explainable rules, optionally blended with a
trained model). The LLM agent never sees or sets the score.
"""

from banking_fraud.features import TransactionFeatures, extract_features
from banking_fraud.scorer import (
    FraudAssessment,
    FraudRiskLevel,
    FraudScorer,
    HybridFraudScorer,
    ModelFraudScorer,
    RuleBasedFraudScorer,
)
from banking_fraud.gateway import FraudAwareExecutionGateway, FraudReasonCode

__all__ = [
    "TransactionFeatures",
    "extract_features",
    "FraudAssessment",
    "FraudRiskLevel",
    "FraudScorer",
    "RuleBasedFraudScorer",
    "ModelFraudScorer",
    "HybridFraudScorer",
    "FraudAwareExecutionGateway",
    "FraudReasonCode",
]
