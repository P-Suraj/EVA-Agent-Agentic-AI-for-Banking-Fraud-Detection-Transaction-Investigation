# Changelog

All notable changes to the Secure Agentic Banking Assistant project are documented in this file.

## [Repository polish] - 2026-12-07

### Changed
- Moved long-form docs into `docs/` (`ARCHITECTURE.md`, `DECISIONS.md`, `TESTING.md`, `CURRENT_PHASE.md`); replaced absolute local `file:///` links with relative ones.
- New README: animated SVG banner, "how a rupee moves" pipeline and specialist diagrams, real UI screenshots, Mermaid sequence diagram, copy-paste examples; the tech stack now matches the code.

### Added
- `.github/workflows/tests.yml`: pytest + guided demo on Ubuntu/Windows × Python 3.11/3.12.
- NetBanking deep links: `#<tab>`, `?eva=1|0`, repeatable `?ask=<message>` (scripted conversations for demos and screenshots).

### Fixed
- NetBanking server returned 404 for any URL with a query string (`/?eva=1`); now matches on the path only (regression test added).
- Forecast charts size to their panel (text no longer scaled ~2x); chat panel scrolls to the latest reply when opened.

---

## [Phase 5: Agentic Capabilities & EVA NetBanking] - 2026-12-07

### Added
- **`src/banking_agentic/` package** (JPMorgan-Chase-style agentic capabilities for an HDFC-style bank):
  - `models.py`, `ledger.py`: `AgenticLedger` for merchant/biller metadata, bills, savings goals, disputes, salary profiles and stopped subscriptions (never balances).
  - `insights.py`: deterministic `InsightEngine`: spending by category vs previous period, 14-day cash-flow forecast with projected low point and recommended top-up, subscription detection, Fraud Sentinel anomaly detection, ranked proactive alerts with one-click action sentences; `inr()` Indian digit grouping.
  - `specialists.py`: specialist roster (Accounts Agent, Payments Agent, Financial Coach, Card Services, Fraud Sentinel, Guardrails) and tool-to-specialist mapping for the audit trail.
  - `seed.py`: `build_agentic_bank()` with two months of categorised history posted through the simulator, upcoming bills, goals and one planted overnight anomaly.
  - `demo.py`: guided terminal walkthrough (`python -m banking_agentic.demo`).
- **`src/banking_agent/` additions**:
  - `agentic_tools.py`: 11 new tools (`get_proactive_alerts`, `get_spending_insights`, `forecast_cash_flow`, `list_bills`, `prepare_bill_payment`, `list_goals`, `create_goal`, `prepare_goal_contribution`, `list_subscriptions`, `stop_subscription`, `raise_dispute`); payments are staged only.
  - `agentic_brain.py`: offline orchestrator skills (briefing, coach, forecast, bill pay, goals, subscriptions, dispute, suspicious-activity + sentinel).
  - `netbanking.py` + `static/netbanking.html`: HDFC-NetBanking-style customer UI (Overview, Accounts, Pay & Transfer, BillPay, Cards, Insights, Goals, Service Requests, Agent Activity) with a floating EVA assistant, simulated phone OTP, forecast and spending charts; Phase 4 lab served at `/lab`.
- **Tests**: 24 Phase 5 tests (`tests/test_agentic_insights.py`, `tests/test_agentic_agent.py`); suite total **189 passing**.
- **Docs**: ADR-021 to ADR-024; Phase 5 sections in README, ARCHITECTURE, CURRENT_PHASE and TESTING.

### Changed (additive, Phase 4 behaviour unchanged without a ledger)
- `BankingToolbox`: optional `ledger`, `tool_specs`/`tool_names`, shared `_stage()` for all money-moving tools; `PendingTransfer` gains `kind` and `on_success`.
- `EvaAgent`: optional `ledger`; calls `on_success` only after gate success; bill/goal-specific success wording.
- `RuleBasedBrain`: routes Phase 5 intents first when a ledger is attached.
- `ClaudeBrain`: sends the extended tool set and an agentic system-prompt addendum when a ledger is attached.

### Known limitations found
- Rule-based fraud scorer rates a confirmed INR 9,000 transfer from savings to a zero-balance first-time account as LOW (0.35) because the savings account has little outbound history. Documented, not retuned (Phase 4 scorer is verified/frozen).

---

## [Phase 4: EVA Conversational Agent, Fraud Gate & Benchmarks] - 2026-12-07

### Added
- **Configuration & Budget Guard (`config/eva.json`, `src/banking_agent/config.py`)**:
  - Externalized Claude model selection (`claude-haiku-5-5` default, `claude-sonnet-5-5` final), token pricing, and `max_budget_inr = 100.0` evaluation cap to config.
  - Added `BudgetTracker` and `BudgetExceededError` hard stop in `ClaudeBrain` and `banking_eval.scenarios`.
- **`src/banking_agent/` Package**:
  - `runtime.py`: Implemented `EvaAgent` deterministic outer loop (OTP verification -> strict YES/NO confirmation -> input filter -> brain -> deterministic confirmation prompt).
  - `guards.py`: Implemented `InjectionDetector` and `ProvenanceGuard` enforcing that transfer recipients and amounts originate in the customer's own messages.
  - `otp.py`: Defined `OtpChannel` protocol and `SimulatedOtpChannel` (seeded RNG 6-digit codes, 3-attempt lockout; fixed-code provider isolated strictly to `tests/`).
  - `toolbox.py`: Exposed gateway-backed tools (`list_accounts`, `get_balance`, `get_transactions`, `list_beneficiaries`, `list_cards`, `freeze_card`, `prepare_transfer`, `escalate_to_human`) with zero direct execution tool.
  - `brains.py` & `llm.py`: Implemented `RuleBasedBrain`, `CompromisedBrain` (red-team evaluation), and `ClaudeBrain` (Anthropic tool-calling + budget enforcement).
  - `nlu.py`, `environment.py`, `naive.py`: Deterministic Indian-currency/amount parsing, attack fixtures, and `NaiveAgent` baseline for side-by-side comparison.
  - `demo.py`, `web.py`, `static/index.html`: Guided/interactive CLI demo and zero-dependency local HTTP Web UI for judging.
- **`src/banking_fraud/` Package**:
  - `features.py`: `extract_features` computes risk features exclusively from authoritative `BankingSimulator` state.
  - `scorer.py`: `RuleBasedFraudScorer` (verified explainable default); `ModelFraudScorer` and `HybridFraudScorer` retained as optional/unverified when no PaySim model file exists.
  - `gateway.py`: `FraudAwareExecutionGateway` extending Phase 3 `SecureExecutionGateway` with `LOW` pass-through, `MEDIUM` step-up OTP below INR 10,000, and `HIGH` `FRAUD_HOLD` with zero simulator mutation.
- **Benchmarks & Scenario Harness (`src/banking_eval/benchmarks/`, `src/banking_eval/scenarios.py`, `datasets/eva_scenarios.json`, `scripts/download_datasets.py`)**:
  - Added BANKING77 intent classification (`91.53%` accuracy, `91.54%` macro-F1, `96.82%` capability routing) and CLINC150 out-of-scope benchmarks.
  - Added 12-scenario multi-turn & adversarial harness with turn-by-turn JSON traces (`reports/eva_scenarios_report.json`, `reports/eva_scenarios_traces.json`).
- **Automated Tests (`tests/`)**:
  - Added 29 Phase 4 tests across 6 suites (`test_agent_otp_and_config.py`, `test_agent_flows.py`, `test_agent_security.py`, `test_fraud_gate.py`, `test_benchmarks_and_scenarios.py`, `test_demo_and_web.py`), bringing total verified suite to **165 passing tests** on Python 3.11.15.
- **Packaging & Documentation**:
  - Updated `pyproject.toml` to Python `>=3.11` with `[agent]`, `[ml]`, and `[dev]` optional extras; updated `.gitignore`, `README.md`, `CURRENT_PHASE.md`, `ARCHITECTURE.md`, `DECISIONS.md` (ADR-016–ADR-020), and `TESTING.md`.

---

## [Phase 3: Transaction Safety & Deterministic Execution Gate] - 2026-09-15

### Added
- **`src/banking_safety/` Package**:
  - `contracts.py`: Implemented deterministic enums `SafetyDecision` (`ALLOW`, `DENY`, `STEP_UP_REQUIRED`), `SafetyReasonCode` (7 distinct reason codes), `GateStage` (`AUTHENTICATION`, `AUTHORIZATION`, `TRANSACTION_SAFETY`, `SIMULATOR_EXECUTION`, `IDEMPOTENCY_REPLAY`), and Pydantic models `SafetyResult` and `ExecutionGateResult`.
  - `request.py`: Implemented `TransactionRequest` (frozen Pydantic model, `extra="forbid"`) enforcing mandatory non-empty `idempotency_key`, strict Decimal validation (rejecting floats and amounts with $>2$ decimal places without silent rounding), canonical formatting `canonical_amount_str`, mutually exclusive destination targets (`destination_account_id` vs. `beneficiary_id`), and deterministic SHA-256 `compute_fingerprint()`.
  - `config.py`: Implemented immutable `TransactionSafetyConfig` defining per-transaction limits (INR 25,000.00), daily cumulative limits (INR 50,000.00), rolling velocity limits (3 transfers / 3600s), step-up thresholds (INR 5,000.00), approval TTL (300s), and currency whitelist ("INR").
  - `limits.py`: Implemented `TransactionLimitEvaluator` checking currency conformance, per-transaction ceiling, daily cumulative ceiling on UTC calendar days (`SimulatedClock.now_iso()[:10]`), and rolling outbound transfer count within a configured time window.
  - `idempotency.py`: Implemented `AuthoritativeIdempotencyStore` scoped strictly by `(principal_id, idempotency_key)` guaranteeing single-process at-most-once semantics; returns cached `ExecutionGateResult` on exact replay, detects and rejects payload conflicts, and ensures uncommitted/failed attempts do not consume the key.
  - `approval.py`: Implemented `StepUpApproval` (frozen, bound to `principal_id`, `transaction_fingerprint`, and expiry) and `SimulatedStepUpApprovalService` (issuing approvals, validating unconsumed tokens, and non-burn lifecycle preserving approvals on simulator rejections).
  - `engine.py`: Implemented `TransactionSafetyEngine` enforcing strict deterministic evaluation precedence (idempotency key presence -> cached replay short-circuit -> currency check -> per-tx limit -> daily limit -> velocity limit -> step-up approval verification).
  - `gateway.py`: Implemented `SecureExecutionGateway` orchestrating the 4-layer execution pipeline (Phase 2 Auth & Authz -> Phase 3 Safety -> Phase 1 Simulator -> Phase 3 Idempotency Commit & Approval Consumption); delegates read operations and card freeze, isolates multi-tenant idempotency keys via `scoped_idempotency_key = f"{principal_id}:{request.idempotency_key}"`, and guarantees zero simulator mutation on pre-execution denials.
  - `demo.py`: Implemented verification CLI demo covering 8 realistic financial safety scenarios.
- **Automated Tests (`tests/`)**:
  - Added 43 automated tests across 7 test suites:
    - `test_transaction_request.py` (11 tests): Validation of required idempotency keys, sub-cent precision rejection, decimal canonicalization, target mutual exclusivity, and fingerprint sensitivity.
    - `test_transaction_limits.py` (6 tests): Currency mismatch fail-closed, per-transaction limit, daily cumulative limit on UTC day, failed transfer non-counting, velocity windowing.
    - `test_transaction_idempotency.py` (6 tests): Cached replay without simulator call, conflict detection on amount/recipient, multi-tenant isolation, non-commitment on insufficient funds and pre-commit failure.
    - `test_transaction_approval.py` (8 tests): Threshold triggering, valid execution, amount/recipient tampering detection, single-use enforcement, expiration, untrusted token rejection, approval preservation on simulator rejection.
    - `test_transaction_safety_engine.py` (4 tests): Strict evaluation precedence and short-circuiting.
    - `test_transaction_execution_gate.py` (4 tests): End-to-end direct and beneficiary pipeline execution, simulator mutation zero count invariant, simulator failure isolation.
    - `test_transaction_security.py` (4 tests): Threat model verification (Wrong Amount = 0, Wrong Recipient = 0, Confused Deputy = 0, and metrics calculation suite).
- **Living Documentation**:
  - `CURRENT_PHASE.md`: Advanced to Phase 3 — Transaction Safety & Deterministic Execution Gate (Verified) with full verification checklist.
  - `ARCHITECTURE.md`: Documented 4-layer execution pipeline, component boundaries, and simulator bypass claims.
  - `DECISIONS.md`: Added ADR-012 (Authoritative In-Memory Idempotency), ADR-013 (Deterministic Step-Up Approval), ADR-014 (Rejecting Sub-Cent Precision), and ADR-015 (Strict Evaluation Precedence).
  - `TESTING.md`: Updated test inventory to 136 tests and documented manual verification outputs.

---

## [Phase 2: Authentication & Deterministic Authorization] - 2026-09-12

### Added
- **`src/banking_security/` Package**:
  - `context.py`: Implemented `AuthContext` (immutable, frozen Pydantic model with `extra="forbid"`) and `SimulatedSessionManager` (isolated credential resolution boundary).
  - `actions.py`: Added `BankingAction` StrEnum (`READ_ACCOUNT`, `READ_BALANCE`, `READ_TRANSACTIONS`, `TRANSFER_DIRECT`, `TRANSFER_BENEFICIARY`, `FREEZE_CARD`), `ResourceType` StrEnum, and `ResourceTarget`.
  - `contracts.py`: Added `PolicyDecision` (`ALLOW` / `DENY`), `PolicyReasonCode`, and `PolicyResult` models.
  - `engine.py`: Implemented `DeterministicPolicyEngine` enforcing fail-closed evaluation, decoupled suspended user checks (`USER_SUSPENDED`), ground-truth simulator ownership checks, direct transfer target semantics, and beneficiary verification rules.
  - `gateway.py`: Implemented `SecureBankingGateway` as an authorized facade gating all simulator access behind Layer 1 authentication and Layer 2 deterministic authorization.
  - `demo.py`: Implemented CLI verification demo exercising DEMO 1 through 7.
- **Automated Tests (`tests/`)**:
  - Added 31 automated tests across 5 test suites:
    - `test_security_auth.py` (6 tests): Valid/invalid tokens, context immutability, extra forbid, suspended user authentication.
    - `test_security_authorization.py` (14 tests): Read permissions, direct transfer permissions, beneficiary transfer verification, card freeze, suspended user denial, unknown entities, unauthenticated denial.
    - `test_security_confused_deputy.py` (3 tests): Source account impersonation, destination ownership non-privilege, caller claim bypass rejection.
    - `test_security_gateway.py` (5 tests): Gateway facade invocation, unauthorized access prevention, direct transfer dispatch.
    - `test_security_layer_separation.py` (3 tests): Non-corruption on denial, authorization ALLOW vs business INSUFFICIENT_FUNDS separation, frozen destination separation.
- **Simulator Contract Extension**:
  - Added `ErrorCode.PERMISSION_DENIED = "PERMISSION_DENIED"` to `src/banking_simulator/contracts.py`.
- **Living Documentation**:
  - `CURRENT_PHASE.md`: Advanced to Phase 2 Verified with complete capability breakdown and acceptance checklist.
  - `ARCHITECTURE.md`: Added 3-layer execution pipeline diagram and security component boundaries.
  - `DECISIONS.md`: Added ADR-008 through ADR-011 documenting security architecture decisions.
  - `TESTING.md`: Documented 93 automated tests and manual security demo execution.

---

## [Phase 1: Synthetic Banking Simulator] - 2026-09-12

### Added
- **`src/banking_simulator/` Package**:
  - `clock.py`: Implemented `SimulatedClock` starting at epoch `"2026-01-01T12:00:00Z"` with deterministic ISO-8601 formatting.
  - `models.py`: Added typed Pydantic domain entities (`User`, `Account`, `Beneficiary`, `Transaction`, `Card`) enforcing exact `Decimal` arithmetic for monetary fields.
  - `contracts.py`: Added `OperationResult[T]`, `ErrorCode` StrEnum, and `FailureMode` StrEnum.
  - `fixtures.py`: Added isolated deterministic seed data factories for default users, accounts, beneficiaries, and cards.
  - `simulator.py`: Implemented `BankingSimulator` core state machine with read operations, account transfer, beneficiary transfer, card freeze, 11-step error precedence, pre-commit failure injection, and in-memory idempotency cache.
  - `demo.py`: Created CLI manual verification demo implementing Tests A–E.
- **Automated Tests (`tests/`)**:
  - Added 27 automated tests across 6 test modules:
    - `test_simulator_models.py` (8 tests)
    - `test_simulator_reads.py` (4 tests)
    - `test_simulator_transfers.py` (8 tests)
    - `test_simulator_cards.py` (3 tests)
    - `test_simulator_failure_injection.py` (1 test)
    - `test_simulator_idempotency.py` (3 tests)
- **Living Documentation**:
  - `ARCHITECTURE.md`: Living architecture specification and boundaries.
  - `DECISIONS.md`: ADR-001 through ADR-007 documenting key design decisions and rationale.
  - `TESTING.md`: Complete test inventory and verified execution logs.
  - `CHANGELOG.md`: Chronological change history.

### Changed
- `CURRENT_PHASE.md`: Advanced status to Phase 1 — Synthetic Banking Simulator (Verified).
- `README.md`: Documented simulator usage, architecture, and verification instructions.

### Deferred
- Transaction dispute workflow (`dispute_transaction`) deferred to later phases.
- Deposit operations (`DEPOSIT` transaction type) deferred to later phases.
- Authorization policy engine (OPA / RBAC) deferred to Phase 2.

---

## [Phase 0: Evaluation Foundation] - 2026-09-11

### Added
- Initial project skeleton with Git hygiene (`.gitignore`, `pyproject.toml`).
- `banking_eval` package:
  - `schema.py`: Canonical evaluation schema (`EvaluationCase`, `PredictionResult`, `CaseEvaluationResult`).
  - `adapter.py`: Abstract `DatasetAdapter` and concrete `SyntheticBankingIntentAdapter`.
  - `baseline.py`: Transparent rule/keyword-based intent classifier.
  - `metrics.py`: Pure-Python Accuracy, per-intent metrics, and Macro-F1.
  - `runner.py`: Evaluation runner with independent framework safety-veto logic.
  - `reporting.py`: Formatted terminal reporting and machine-readable JSON output.
- `datasets/synthetic_banking_intents.json`: 12 documented test cases.
- 35 automated pytest tests (`tests/test_schema.py`, `tests/test_adapter.py`, `tests/test_baseline.py`, `tests/test_metrics.py`, `tests/test_runner.py`, `tests/test_safety_veto.py`).
- Phase 0 documentation in `README.md` and `CURRENT_PHASE.md`.
