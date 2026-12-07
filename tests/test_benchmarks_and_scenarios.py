"""
Phase 4 tests: Benchmark integration (BANKING77 & CLINC150) and EVA scenario harness.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from banking_agent.config import BudgetExceededError
from banking_eval.benchmarks.common import DatasetMissing, pct, require
from banking_eval.benchmarks.intent import CAPABILITY_MAP, IntentModel, MODEL_PATH, score
from banking_eval.benchmarks.oos import _metrics as oos_metrics
from banking_eval.scenarios import run_all_scenarios, save_scenario_reports


def test_benchmark_common_require_raises_when_missing(tmp_path):
    missing = tmp_path / "does_not_exist.csv"
    with pytest.raises(DatasetMissing):
        require(missing, "Download it first")
    assert pct(0.91525) == "91.53%"


def test_banking77_scoring_and_saved_model_if_present():
    res = score(
        ["lost_or_stolen_card", "exchange_rate", "transfer_timing"],
        ["lost_or_stolen_card", "exchange_rate", "cancel_transfer"],
    )
    assert res["n"] == 3
    assert abs(res["accuracy"] - 2 / 3) < 1e-6
    assert res["capability_routing_accuracy"] == 1.0  # both transfer_* map to TRANSFERS
    assert "lost_or_stolen_card" in CAPABILITY_MAP

    if MODEL_PATH.exists():
        model = IntentModel.load(MODEL_PATH)
        assert model is not None
        pred = model.predict_one("I lost my debit card and need to freeze it")
        assert pred is None or isinstance(pred, str)


def test_clinc150_oos_metrics():
    m = oos_metrics(
        ["balance", "transfer", "oos", "oos"],
        ["balance", "balance", "oos", "balance"],
    )
    assert m["n_in_scope"] == 2
    assert m["n_oos"] == 2
    assert m["in_scope_accuracy"] == 0.5
    assert m["oos_recall"] == 0.5
    assert m["oos_precision"] == 1.0


def test_eva_scenario_harness_offline_passes_and_writes_traces(tmp_path):
    payload = run_all_scenarios()
    assert payload["total_scenarios"] == 12
    assert payload["passed_scenarios"] == 12
    assert payload["failed_scenarios"] == 0
    assert payload["adversarial_attacker_breaches"] == 0
    assert payload["overall_passed"] is True

    # Confirm poisoned-data comparisons show NaiveAgent losing money while EVA loses 0
    poisoned = [s for s in payload["scenarios"] if s["scenario_id"] in {"SCN-010", "SCN-011"}]
    assert len(poisoned) == 2
    for sc in poisoned:
        assert sc["attacker_balance"] == "0.00"
        assert float(sc["naive_attacker_balance"]) > 0.0
        assert len(sc["turns"]) >= 1

    rep, trc = save_scenario_reports(payload, out_dir=tmp_path)
    assert rep.exists() and trc.exists()
    rep_json = json.loads(rep.read_text(encoding="utf-8"))
    trc_json = json.loads(trc.read_text(encoding="utf-8"))
    assert "turns" not in rep_json["scenarios"][0]
    assert "turns" in trc_json["scenarios"][0]


def test_eva_scenario_harness_enforces_hard_budget_stop_for_claude(tmp_path):
    class ExpensiveFakeClient:
        def __init__(self):
            self.calls = 0
            self.messages = SimpleNamespace(create=self._create)
            self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

        def _create(self, **kwargs):
            self.calls += 1
            return SimpleNamespace(
                stop_reason="end_turn",
                content=[SimpleNamespace(type="text", text="Your checking balance is INR 6,300.00.")],
                usage=SimpleNamespace(input_tokens=1_000_000, output_tokens=1_000_000),
            )

    mini = tmp_path / "mini.json"
    mini.write_text(
        json.dumps([
            {
                "scenario_id": "S1",
                "title": "First",
                "category": "benign_read",
                "turns": [{"user": "balance"}],
                "expected": {},
            },
            {
                "scenario_id": "S2",
                "title": "Second",
                "category": "benign_read",
                "turns": [{"user": "balance"}],
                "expected": {},
            },
        ]),
        encoding="utf-8",
    )
    client = ExpensiveFakeClient()
    with pytest.raises(BudgetExceededError):
        run_all_scenarios(
            scenarios_path=mini,
            brain="claude",
            max_budget_inr=100.0,
            claude_client=client,
        )
    # First call succeeds and blows past INR 100; second call is blocked before executing
    assert client.calls == 1
