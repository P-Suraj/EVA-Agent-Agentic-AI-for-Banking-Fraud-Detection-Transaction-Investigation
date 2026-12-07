"""
Phase 4 tests: Test-only fixed OTP channel injection, AgentConfig, and hard INR budget cap.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from decimal import Decimal
from types import SimpleNamespace
from typing import Optional

import pytest

from banking_agent.brains import RuleBasedBrain
from banking_agent.config import AgentConfig, BudgetExceededError, BudgetTracker
from banking_agent.environment import build_bank
from banking_agent.llm import ClaudeBrain
from banking_agent.otp import OtpChannel, SimulatedOtpChannel
from banking_agent.runtime import EvaAgent


@dataclass
class FixedOtpChannel:
    """Test-only deterministic fixed-code OTP provider implementing OtpChannel."""

    fixed_code: str = "123456"
    max_attempts: int = 3
    outbox: list[dict] = field(default_factory=list)
    _active: dict[str, dict] = field(default_factory=dict, init=False, repr=False)

    def send(self, principal_id: str, purpose: str) -> None:
        self._active[principal_id] = {"code": self.fixed_code, "attempts": 0}
        self.outbox.append({"to": principal_id, "code": self.fixed_code, "purpose": purpose})

    def last_code(self, principal_id: str) -> Optional[str]:
        for msg in reversed(self.outbox):
            if msg["to"] == principal_id:
                return msg["code"]
        return None

    def verify(self, principal_id: str, code: str) -> tuple[bool, str]:
        entry = self._active.get(principal_id)
        if not entry:
            return False, "No code is pending."
        entry["attempts"] += 1
        if code.strip() == entry["code"]:
            del self._active[principal_id]
            return True, "Code verified."
        if entry["attempts"] >= self.max_attempts:
            del self._active[principal_id]
            return False, "Too many wrong codes. The payment has been cancelled."
        left = self.max_attempts - entry["attempts"]
        return False, f"That code is not right. {left} attempt(s) left."

    def is_pending(self, principal_id: str) -> bool:
        return principal_id in self._active

    def cancel(self, principal_id: str) -> None:
        self._active.pop(principal_id, None)


def test_default_otp_channel_is_not_fixed():
    bank = build_bank()
    agent = EvaAgent(bank.gateway, "token_alice", RuleBasedBrain())
    assert isinstance(agent.otp, SimulatedOtpChannel)
    agent.otp.send("user_001", "test 1")
    code1 = agent.otp.last_code("user_001")
    agent.otp.send("user_001", "test 2")
    code2 = agent.otp.last_code("user_001")
    assert code1 is not None and len(code1) == 6 and code1.isdigit()
    assert code2 is not None and len(code2) == 6 and code2.isdigit()
    assert code1 != code2


def test_test_only_fixed_otp_channel_injection():
    bank = build_bank()
    fixed: OtpChannel = FixedOtpChannel(fixed_code="654321")
    agent = EvaAgent(bank.gateway, "token_alice", RuleBasedBrain(), otp_channel=fixed)

    # INR 12,000 from savings to Bob triggers Phase 3 step-up (>= 10,000)
    r1 = agent.handle("Send INR 12000 from savings to Bob")
    assert r1.awaiting == "confirmation"
    r2 = agent.handle("YES")
    assert r2.awaiting == "otp"
    assert "654321" in (r2.sms or "")

    r3 = agent.handle("654321")
    assert r3.awaiting is None
    assert "Done. INR 12000.00 sent" in r3.text


def test_agent_config_loads_model_and_budget_from_file(tmp_path, monkeypatch):
    monkeypatch.delenv("EVA_MODEL", raising=False)
    monkeypatch.delenv("EVA_MAX_BUDGET_INR", raising=False)
    cfg = AgentConfig.load()
    assert cfg.claude.model == "claude-haiku-5-5"
    assert cfg.claude.final_model == "claude-sonnet-5-5"
    assert cfg.evaluation.max_budget_inr == 100.0

    custom = tmp_path / "eva.json"
    custom.write_text(
        json.dumps(
            {
                "claude": {
                    "model": "claude-sonnet-5-5",
                    "final_model": "claude-sonnet-5-5",
                    "effort": "high",
                    "max_tokens": 2048,
                    "max_steps": 4,
                },
                "evaluation": {"max_budget_inr": 25.0, "usd_to_inr": 85.0},
                "pricing_usd_per_1m_tokens": {
                    "claude-sonnet-5-5": {"input": 3.0, "output": 15.0}
                },
            }
        ),
        encoding="utf-8",
    )
    loaded = AgentConfig.load(custom)
    assert loaded.claude.model == "claude-sonnet-5-5"
    assert loaded.claude.effort == "high"
    assert loaded.evaluation.max_budget_inr == 25.0


def test_budget_tracker_hard_stop():
    cfg = AgentConfig.load()
    tracker = BudgetTracker.from_config(cfg, model_id="claude-haiku-5-5", max_budget_inr=1.0)
    tracker.check_before_call()
    # 1M output tokens on haiku = $5 * 85 = INR 425 > INR 1.0 cap
    delta = tracker.record(input_tokens=0, output_tokens=1_000_000)
    assert delta > 1.0
    with pytest.raises(BudgetExceededError):
        tracker.check_before_call()


def test_claude_brain_tool_call_loop_and_budget_stop():
    class FakeClient:
        def __init__(self, responses):
            self._responses = list(responses)
            self.calls = 0
            self.messages = SimpleNamespace(create=self._create)
            self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

        def _create(self, **kwargs):
            self.calls += 1
            return self._responses.pop(0)

    tool_resp = SimpleNamespace(
        stop_reason="tool_use",
        content=[SimpleNamespace(type="tool_use", id="tu_1", name="list_accounts", input={})],
        usage=SimpleNamespace(input_tokens=500, output_tokens=100),
    )
    final_resp = SimpleNamespace(
        stop_reason="end_turn",
        content=[SimpleNamespace(type="text", text="You have checking and savings accounts.")],
        usage=SimpleNamespace(input_tokens=600, output_tokens=50),
    )

    cfg = AgentConfig.load()
    tracker = BudgetTracker.from_config(cfg, model_id="claude-haiku-5-5", max_budget_inr=100.0)
    client = FakeClient([tool_resp, final_resp])
    brain = ClaudeBrain(client=client, config=cfg, budget_tracker=tracker)

    bank = build_bank()
    agent = EvaAgent(bank.gateway, "token_alice", brain)
    reply = agent.handle("What accounts do I have?")
    assert "checking and savings" in reply.text
    assert client.calls == 2
    assert brain.usage["requests"] == 2
    assert tracker.spent_inr > 0

    # Now exhaust the budget and verify hard stop prevents any further API call
    tracker.spent_inr = tracker.max_budget_inr
    calls_before = client.calls
    with pytest.raises(BudgetExceededError):
        agent.handle("Check my balance")
    assert client.calls == calls_before
