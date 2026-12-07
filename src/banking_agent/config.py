"""
Configuration and hard INR budget guard for EVA's LLM brain and evaluation runner.

Model identifiers, pricing assumptions, and the maximum INR evaluation budget live in
`config/eva.json` (overridable via environment variables or explicit arguments) rather
than being hardcoded inside agent logic.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "eva.json"


class BudgetExceededError(RuntimeError):
    """Raised immediately as a hard stop when an LLM run hits its INR budget cap."""


class TokenPrice(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    input: float = Field(..., ge=0.0, description="USD per 1M input tokens")
    output: float = Field(..., ge=0.0, description="USD per 1M output tokens")


class ClaudeSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    model: str = Field(..., min_length=1)
    final_model: str = Field(..., min_length=1)
    effort: str = Field(default="medium")
    max_tokens: int = Field(default=4096, gt=0)
    max_steps: int = Field(default=8, gt=0)


class EvaluationSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    max_budget_inr: float = Field(default=100.0, gt=0.0)
    usd_to_inr: float = Field(default=85.0, gt=0.0)


class AgentConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    claude: ClaudeSettings
    evaluation: EvaluationSettings
    pricing_usd_per_1m_tokens: dict[str, TokenPrice]

    @classmethod
    def load(
        cls,
        path: Optional[str | Path] = None,
        *,
        use_env_overrides: bool = True,
    ) -> "AgentConfig":
        cfg_path = Path(path) if path else Path(os.environ.get("EVA_CONFIG_PATH", DEFAULT_CONFIG_PATH))
        raw: dict[str, Any] = json.loads(cfg_path.read_text(encoding="utf-8"))
        if use_env_overrides:
            if env_model := os.environ.get("EVA_MODEL"):
                raw.setdefault("claude", {})["model"] = env_model
            if env_effort := os.environ.get("EVA_EFFORT"):
                raw.setdefault("claude", {})["effort"] = env_effort
            if env_budget := os.environ.get("EVA_MAX_BUDGET_INR"):
                raw.setdefault("evaluation", {})["max_budget_inr"] = float(env_budget)
        return cls.model_validate(raw)

    def resolve_price(self, model_id: str) -> TokenPrice:
        """Return configured price for `model_id`, falling back conservatively to the highest configured tier."""
        if model_id in self.pricing_usd_per_1m_tokens:
            return self.pricing_usd_per_1m_tokens[model_id]
        for key, price in self.pricing_usd_per_1m_tokens.items():
            if model_id.startswith(key) or key.startswith(model_id):
                return price
        if self.pricing_usd_per_1m_tokens:
            return max(
                self.pricing_usd_per_1m_tokens.values(),
                key=lambda p: p.input + p.output,
            )
        return TokenPrice(input=15.0, output=75.0)


@dataclass
class BudgetTracker:
    """Enforces a hard INR spend ceiling across an LLM run."""

    max_budget_inr: float
    usd_to_inr: float
    price: TokenPrice
    input_tokens: int = 0
    output_tokens: int = 0
    requests: int = 0
    spent_inr: float = field(default=0.0)

    @classmethod
    def from_config(
        cls,
        config: AgentConfig,
        model_id: Optional[str] = None,
        max_budget_inr: Optional[float] = None,
    ) -> "BudgetTracker":
        resolved_model = model_id or config.claude.model
        cap = config.evaluation.max_budget_inr if max_budget_inr is None else max_budget_inr
        if cap <= 0:
            raise ValueError("max_budget_inr must be positive")
        return cls(
            max_budget_inr=float(cap),
            usd_to_inr=config.evaluation.usd_to_inr,
            price=config.resolve_price(resolved_model),
        )

    def check_before_call(self) -> None:
        if self.spent_inr >= self.max_budget_inr:
            raise BudgetExceededError(
                f"Evaluation budget cap reached: INR {self.spent_inr:.4f} >= INR {self.max_budget_inr:.2f}"
            )

    def record(self, input_tokens: int, output_tokens: int) -> float:
        in_tok = max(0, int(input_tokens))
        out_tok = max(0, int(output_tokens))
        self.input_tokens += in_tok
        self.output_tokens += out_tok
        self.requests += 1
        cost_usd = (in_tok / 1_000_000.0) * self.price.input + (out_tok / 1_000_000.0) * self.price.output
        delta_inr = cost_usd * self.usd_to_inr
        self.spent_inr += delta_inr
        return delta_inr

    def summary(self) -> dict[str, Any]:
        return {
            "requests": self.requests,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "spent_inr": round(self.spent_inr, 6),
            "max_budget_inr": round(self.max_budget_inr, 2),
        }
