# Current Phase: Phase 5 — Agentic Capabilities & EVA NetBanking

## Status: VERIFIED & COMPLETED

Goal: bring JPMorgan-Chase-style agentic capabilities to an HDFC-style retail bank by advancing EVA from a
reactive chatbot into a proactive orchestrator of specialist agents, without weakening any Phase 1–4 guarantee.

### IMPLEMENTED & VERIFIED (Phase 5)
- **Proactive briefing**: ranked alerts from Fraud Sentinel, Financial Coach, Payments Agent and Card Services, each with a one-click action sentence the customer sends to EVA.
- **Financial Coach**: spending by category vs previous 30 days, discretionary spike alerts, 14-day cash-flow forecast (bills, salary, usual daily spend) with projected low point and recommended top-up; savings goals (create / contribute); subscription review.
- **Payments Agent**: BillPay for registered billers (amount from biller record, bill must be named by the customer); all payments staged, confirmed by the customer, scored by the fraud gate, OTP when required; bill marked PAID only after gate success.
- **Card Services**: block card, stop recurring merchant charges.
- **Fraud Sentinel**: flags first-time-merchant payments that are ≥3x the typical amount or made 00:00–05:00; dispute flow blocks the linked card, opens a dispute case and escalates; no refunds promised.
- **EVA NetBanking UI**: HDFC-NetBanking-style concept web app (`python -m banking_agent.netbanking`), every button routed through EVA; Phase 4 lab at `/lab`.
- **Claude brain**: extended tool set + agentic prompt when the ledger is attached; offline rule brain covers every skill without an API key.

### Phase 5 Acceptance Checklist
| # | Criterion | Status | Verification Note |
|---|---|---|---|
| 1 | Phase 0–4 regression suite unchanged | VERIFIED | 165 earlier tests pass untouched |
| 2 | 24 Phase 5 tests | VERIFIED | 189/189 total |
| 3 | No agent-computed amount can ground a transfer | VERIFIED | Goal contribution without stated amount blocked; coach only quotes the sentence |
| 4 | Ledger side effects only after gate success | VERIFIED | Failed card bill stays DUE |
| 5 | Mule transfer held with zero simulator calls in agentic bank | VERIFIED | `MagicMock(wraps=sim.transfer).call_count == 0` |
| 6 | Cross-customer isolation for insights and disputes | VERIFIED | Bob never sees Alice's anomaly/goals; Alice cannot dispute Bob's tx |
| 7 | Scenario harness unchanged | VERIFIED | 12/12 scenarios, 0 adversarial breaches |
| 8 | NetBanking UI | VERIFIED (HTTP/API) | Endpoints tested; visual layout not covered by automated tests |

### Known Limitations (Phase 5)
- Rule-based fraud scorer under-scores transfers from low-history accounts (confirmed INR 9,000 savings → zero-balance new account = LOW 0.35). Candidate for Phase 6 calibration.
- No autopay/standing-mandate execution; bills are reminded and paid on request only.
- Forecast is a deterministic heuristic (average discretionary spend), not a statistical model.
- Single-process in-memory state; simulated clock fixed at 2026-03-02 10:00 UTC for the agentic bank.

---

# Previous Phase: Phase 4 — EVA Conversational Agent, Fraud Gate & Benchmarks

## Status: VERIFIED & COMPLETED

---

## Capabilities Breakdown

### IMPLEMENTED & VERIFIED
- **EVA Conversational Runtime (`banking_agent.runtime.EvaAgent`)**:
  - Deterministic state machine wrapping the reasoning brain: `OTP verification -> Customer YES/NO confirmation -> Input injection filter -> Brain tool-calling -> Deterministic transfer summary`.
  - No tool can execute a transfer directly (`prepare_transfer` only stages a `PendingTransfer`).
- **Deterministic Guards (`banking_agent.guards`)**:
  - `InjectionDetector` blocks prompt-override attempts in customer input and flags instruction-like text inside bank records (`beneficiary.name`, `transaction.reference`).
  - `ProvenanceGuard` requires both the transfer recipient and exact amount to originate in the customer's own messages in the active request window.
  - Confirmed via `CompromisedBrain` vs `NaiveAgent`: poisoned-data attacks drain funds from `NaiveAgent` while `EvaAgent` loses `INR 0.00`.
- **OTP Interface & Test-Only Fixed Provider (`banking_agent.otp`)**:
  - `OtpChannel` protocol defines the out-of-band OTP contract.
  - `SimulatedOtpChannel` (seeded RNG 6-digit codes, 3-attempt lockout) is always the default in normal runs.
  - `FixedOtpChannel` exists strictly inside `tests/` for deterministic test injection and is never imported or defaulted by production/demo code.
- **Configurable Claude Brain & Hard INR Budget Cap (`banking_agent.config`, `banking_agent.llm`)**:
  - Model IDs (`claude-haiku-5-5` for frequent runs, `claude-sonnet-5-5` for final runs), token pricing, and evaluation cap (`max_budget_inr = 100.0`) live in [config/eva.json](../config/eva.json) (not hardcoded in agent logic).
  - `BudgetTracker` enforces a hard stop (`BudgetExceededError`) before any LLM API call once spend reaches the configured INR cap.
- **Fraud-Aware Execution Gateway (`banking_fraud`)**:
  - `extract_features` computes risk signals strictly from authoritative `BankingSimulator` state.
  - `RuleBasedFraudScorer` (verified default) produces explainable `[0, 1]` scores: `LOW` proceeds to Phase 3 checks, `MEDIUM` (`>= 0.40`) triggers OTP step-up even below the INR 10,000 threshold, and `HIGH` (`>= 0.70`) holds the payment (`FRAUD_HOLD`) with **0 simulator mutations** even if an approval token is supplied.
  - `ModelFraudScorer` and `HybridFraudScorer` (PaySim ML) are retained as optional and **unverified** (no `models/fraud_paysim.pkl` artifact is shipped).
- **Phase 3 Policy Alignment**:
  - `TransactionSafetyConfig` defaults remain unchanged: INR `25,000.00` per-transaction limit, INR `50,000.00` daily limit, `3` transfers per `3600s` rolling velocity window, INR `10,000.00` step-up threshold, and `300s` approval TTL. *(Note: earlier Phase 3 docs misstated the default step-up threshold as INR 5,000; `banking_safety.demo` uses a local INR 5,000 config override while `TransactionSafetyConfig` has always defaulted to INR 10,000.00.)*
- **Benchmarks & Scenario Harness (`banking_eval.benchmarks`, `banking_eval.scenarios`)**:
  - BANKING77 intent classification & capability routing benchmark (`IntentModel` optionally augments `RuleBasedBrain` for out-of-tool support escalation).
  - CLINC150 out-of-scope (OOS) detection benchmark (`threshold` vs `oos-class`).
  - `banking_eval.scenarios` runs 12 multi-turn & adversarial scenarios, captures turn-by-turn traces, compares `NaiveAgent` vs `EvaAgent`, and enforces the hard INR 100 budget cap.
- **CLI & Web Demo Interfaces (`banking_agent.demo`, `banking_agent.web`)**:
  - Guided 5-part CLI showcase and `--interactive` chat REPL.
  - Zero-dependency local Web UI (`http.server`) with live simulator state, phone SMS OTP banner, fraud/guard telemetry, and one-click red-team attack demos.

### OPTIONAL / UNVERIFIED
- **PaySim Fraud ML Model (`ModelFraudScorer` / `HybridFraudScorer`)**: `datasets/external/paysim/paysim.csv` and `models/fraud_paysim.pkl` are not included (Kaggle credentials required); ML scoring is unverified and disabled by default.
- **Live Anthropic API Runs**: `ClaudeBrain` and `banking_eval.scenarios --brain claude` are verified with mocked Anthropic SDK responses and `BudgetTracker` unit tests; live paid API calls require `ANTHROPIC_API_KEY`.

### KNOWN LIMITATIONS
- **Single-Process In-Memory Simulation**: State, sessions, OTPs, idempotency records, and fraud logs exist only in memory for the current process.
- **Simulated Credentials & OTP**: `SimulatedSessionManager` and `SimulatedOtpChannel` demonstrate architectural trust boundaries rather than cryptographic MFA/JWT.
- **Academic / Hackathon Harness**: Not connected to real banking rails or persistent databases.

---

## Phase 4 Acceptance Checklist

| # | Criterion | Status | Verification Note |
|---|---|---|---|
| 1 | Phase 0–3 regression suite passes untouched | VERIFIED | All 136 Phase 0–3 tests pass on Python 3.11.15 |
| 2 | Phase 4 tests cover agent, OTP, config, fraud, security, benchmarks, demos | VERIFIED | 29 new tests pass (165/165 total) |
| 3 | Test-only fixed OTP provider isolated from production defaults | VERIFIED | `FixedOtpChannel` lives in `tests/`; `EvaAgent` defaults to `SimulatedOtpChannel` |
| 4 | Model name & ₹100 hard budget cap driven by config | VERIFIED | `config/eva.json` + `BudgetTracker` hard stop verified by tests |
| 5 | Rules-only fraud default; HIGH risk yields 0 simulator mutations | VERIFIED | Verified with `MagicMock(wraps=sim.transfer)` (`call_count == 0`) |
| 6 | Prompt injection & poisoned data blocked under `CompromisedBrain` | VERIFIED | `NaiveAgent` loses INR 4,000 / 3,500; `EvaAgent` loses INR 0.00 |
| 7 | Multi-turn scenario harness & traces pass | VERIFIED | 12/12 scenarios pass with 0 adversarial breaches (`reports/eva_scenarios_*.json`) |
| 8 | CLI & Web UI demos functional | VERIFIED | `banking_agent.demo` and `banking_agent.web` HTTP endpoints verified |
| 9 | BANKING77 & CLINC150 benchmarks verified | VERIFIED | Freshly executed in `.venv` (`reports/banking77.json`, `reports/clinc150.json`) |
