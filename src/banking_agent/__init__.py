"""
Phase 4: EVA agent layer.

"LLMs reason; deterministic systems enforce." The brain (LLM or offline rules) decides which
tools to call. Everything that protects the customer (authorization, confirmation, OTP,
fraud gate, provenance checks, input filtering) runs in deterministic code around it.
"""

from banking_agent.brains import AgentBrain, CompromisedBrain, RuleBasedBrain
from banking_agent.config import AgentConfig, BudgetExceededError, BudgetTracker
from banking_agent.environment import Bank, build_bank
from banking_agent.otp import OtpChannel, SimulatedOtpChannel
from banking_agent.runtime import AgentReply, EvaAgent
from banking_agent.toolbox import TOOL_SPECS, BankingToolbox

__all__ = [
    "AgentBrain",
    "AgentConfig",
    "BudgetExceededError",
    "BudgetTracker",
    "RuleBasedBrain",
    "CompromisedBrain",
    "Bank",
    "build_bank",
    "OtpChannel",
    "SimulatedOtpChannel",
    "EvaAgent",
    "AgentReply",
    "BankingToolbox",
    "TOOL_SPECS",
]
