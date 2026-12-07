# System Architecture

## Architectural Principle
> *"LLMs reason; deterministic systems enforce."*

The architecture enforces strict structural separation across independent, deterministic layers. Security, policy, transaction safety, and fraud gates precede and wrap all generative or conversational agent reasoning.

---

## Component Boundaries

```
config/
└── eva.json                 - Configurable Claude model IDs, pricing, and INR 100 hard budget cap

src/
├── banking_eval/            [Phase 0 & Phase 4: Evaluation Foundation & Scenario Harness]
│   ├── schema.py            - Canonical typed evaluation test case models
│   ├── adapter.py           - Deterministic dataset conversion interface
│   ├── baseline.py          - Deterministic keyword rule baseline
│   ├── metrics.py           - Pure-Python Accuracy and Macro-F1 calculations
│   ├── runner.py            - Evaluation runner with independent safety-veto logic
│   ├── reporting.py         - Human-readable CLI and JSON report generator
│   ├── scenarios.py         - Multi-turn conversational & adversarial EVA scenario runner + traces
│   └── benchmarks/          - BANKING77 (intent) and CLINC150 (out-of-scope) benchmarks
│       ├── common.py
│       ├── intent.py
│       └── oos.py
│
├── banking_simulator/       [Phase 1: Synthetic Banking Simulator - FROZEN]
│   ├── clock.py             - Deterministic SimulatedClock (zero datetime.now calls)
│   ├── models.py            - Domain models (User, Account, Beneficiary, Transaction, Card)
│   ├── contracts.py         - OperationResult[T], ErrorCode, FailureMode
│   ├── fixtures.py          - Deterministic seed state factories
│   ├── simulator.py         - In-memory state machine (transfers, card freeze, failure injection)
│   └── demo.py              - CLI verification suite (Tests A-E)
│
├── banking_security/        [Phase 2: Authentication & Deterministic Authorization - FROZEN]
│   ├── context.py           - AuthContext (immutable) & SimulatedSessionManager
│   ├── actions.py           - BankingAction StrEnum, ResourceTarget, ResourceType
│   ├── contracts.py         - PolicyDecision, PolicyReasonCode, PolicyResult
│   ├── engine.py            - DeterministicPolicyEngine (rule evaluation)
│   ├── gateway.py           - SecureBankingGateway (authorized simulator facade)
│   └── demo.py              - Security verification CLI demo (DEMO 1-7)
│
├── banking_safety/          [Phase 3: Transaction Safety & Deterministic Execution Gate - FROZEN]
│   ├── contracts.py         - SafetyDecision, SafetyReasonCode, SafetyResult, ExecutionGateResult
│   ├── request.py           - TransactionRequest (strict validation, mandatory key, canonical fingerprint)
│   ├── config.py            - TransactionSafetyConfig (immutable limit and threshold values)
│   ├── limits.py            - TransactionLimitEvaluator (public clock API, per-tx, daily, velocity)
│   ├── idempotency.py       - AuthoritativeIdempotencyStore (scoped to principal_id + key)
│   ├── approval.py          - StepUpApproval & SimulatedStepUpApprovalService (verify -> execute -> consume)
│   ├── engine.py            - TransactionSafetyEngine (orchestrates rules in deterministic order)
│   ├── gateway.py           - SecureExecutionGateway (authorized & safety-gated execution facade)
│   └── demo.py              - Safety verification CLI demo (DEMO 1-8)
│
├── banking_fraud/           [Phase 4: Fraud Risk Scoring & Gate - VERIFIED (Rules Default)]
│   ├── features.py          - TransactionFeatures & extract_features (authoritative simulator state)
│   ├── scorer.py            - RuleBasedFraudScorer (default), ModelFraudScorer & HybridFraudScorer (optional/unverified)
│   └── gateway.py           - FraudAwareExecutionGateway (adds LOW / MEDIUM step-up / HIGH hold)
│
└── banking_agent/           [Phase 4: EVA Conversational Agent & Demo UI - VERIFIED]
    ├── config.py            - AgentConfig & BudgetTracker (hard INR spend cap enforcement)
    ├── nlu.py               - Deterministic amount parsing, yes/no detection, account words
    ├── guards.py            - InjectionDetector & ProvenanceGuard (outside the model)
    ├── otp.py               - OtpChannel Protocol & SimulatedOtpChannel (seeded RNG default)
    ├── toolbox.py           - BankingToolbox (gateway-backed tools; prepare_transfer only, no execute)
    ├── brains.py            - RuleBasedBrain (offline), CompromisedBrain (attack sim)
    ├── llm.py               - ClaudeBrain (Anthropic SDK tool-calling + BudgetTracker)
    ├── runtime.py           - EvaAgent deterministic loop (OTP -> Confirm -> Input Filter -> Brain)
    ├── environment.py       - build_bank & adversarial fixtures (poisoned payee / tx)
    ├── naive.py             - NaiveAgent baseline (unprotected direct simulator comparison)
    ├── demo.py              - CLI demo (guided showcase & --interactive mode)
    ├── web.py               - Zero-dependency local HTTP Web UI server (red-team lab)
    ├── agentic_tools.py     - [Phase 5] Agentic tool specs + AgenticToolsMixin (insights, bills, goals, disputes)
    ├── agentic_brain.py     - [Phase 5] Offline orchestrator skills routing to specialist agents
    ├── netbanking.py        - [Phase 5] EVA NetBanking server (customer UI at /, lab at /lab)
    └── static/
        ├── index.html       - Red-team lab frontend (Phase 4)
        └── netbanking.html  - [Phase 5] HDFC-NetBanking-style customer UI with floating EVA assistant

src/banking_agentic/         [Phase 5: Agentic Capabilities - VERIFIED]
├── models.py                - Merchant, Bill, Goal, Dispute, Alert records (no money lives here)
├── ledger.py                - AgenticLedger: merchant/biller metadata, bills, goals, disputes, stopped subscriptions
├── insights.py              - InsightEngine: spending, cash-flow forecast, subscriptions, anomaly sentinel, alerts
├── specialists.py           - Specialist roster (Accounts, Payments, Financial Coach, Card Services,
│                              Fraud Sentinel, Guardrails) and tool -> specialist mapping
├── seed.py                  - build_agentic_bank(): 2 months of categorised history as real simulator transfers
└── demo.py                  - Guided terminal walkthrough of the agentic story
```

---

## Layered Execution Flow

Every customer message and state-changing transaction passes through deterministic enforcement around the reasoning brain:

```
[Customer Message]
       ↓
[EVA Runtime (banking_agent/runtime.py)]
1. Pending OTP? -> Verify 6-digit code via trusted OtpChannel -> Issue StepUpApproval -> Gate
2. Pending Confirmation? -> Strict YES/NO check (YES -> Gate; NO/topic change -> Discard)
3. Input Filter -> InjectionDetector blocks override/jailbreak prompts before brain sees them
4. Brain (RuleBasedBrain | ClaudeBrain | CompromisedBrain) -> Plans & calls BankingToolbox
5. Prepared Transfer? -> Runtime (not model) renders exact details and asks customer YES/NO

       ↓ (Only after customer YES, and OTP if required)
[Layer 1: Authentication Boundary (SimulatedSessionManager)]
- Resolves opaque session_token -> immutable AuthContext. Fail-closed on unknown/missing token.

       ↓
[Layer 2: Deterministic Authorization Engine (DeterministicPolicyEngine)]
- Checks standing (SUSPENDED -> DENY) & resource ownership against simulator state.

       ↓
[Layer 3: Transaction Safety & Deterministic Gate (TransactionSafetyEngine)]
- Mandatory idempotency key, replay/conflict detection, INR currency check,
  per-tx (25,000), daily (50,000), velocity (3/hr), and step-up threshold (>= 10,000).

       ↓
[Layer 3b: Fraud Risk Gate (FraudAwareExecutionGateway)]
- Extracts TransactionFeatures from authoritative simulator state (never from LLM/user text).
- RuleBasedFraudScorer (default, explainable):
  * LOW    (< 0.40): Proceeds to Phase 3 gate / simulator.
  * MEDIUM (>= 0.40): Requires verified StepUpApproval (OTP), even below INR 10,000.
  * HIGH   (>= 0.70): Returns FRAUD_HOLD; simulator mutation count = 0.

       ↓ (Only after Layers 1, 2, 3, and 3b all allow)
[Layer 4: Business State Mutation (BankingSimulator)]
- Atomic Decimal balance updates, POSTED transaction recording, idempotency commit & approval consumption.
```

---

## Phase 5: Agentic Layer (JPMorgan-style capabilities, same enforcement)

EVA becomes an orchestrator over specialist agents. Each tool belongs to one specialist, and every audit-trail
event is tagged with the specialist (or `Guardrails`) that produced it.

| Specialist | Capability | Tools |
|---|---|---|
| Financial Coach | Proactive briefing, spending insights vs previous period, 14-day cash-flow forecast with shortfall + top-up recommendation, savings goals, subscription review | `get_proactive_alerts`, `get_spending_insights`, `forecast_cash_flow`, `list_goals`, `create_goal`, `prepare_goal_contribution`, `list_subscriptions` |
| Payments Agent | Transfers and bill payments (prepare only) | `prepare_transfer`, `list_beneficiaries`, `list_bills`, `prepare_bill_payment` |
| Card Services | Card block, stop recurring card charges | `list_cards`, `freeze_card`, `stop_subscription` |
| Fraud Sentinel | Anomaly detection (first-time merchant + 3x typical amount or 00:00–05:00), disputes, escalation | `raise_dispute`, `escalate_to_human` |
| Guardrails | Input filter, provenance, YES/NO, OTP, policy, limits, fraud gate | (deterministic code, not tools) |

```
[Proactive loop]  InsightEngine (deterministic, reads only gateway-authorized data)
                  -> Alerts {severity, specialist, title, body, action sentence}
                  -> shown in UI / greeting; clicking an action sends that sentence AS the customer

[Money-moving agentic tools] prepare_bill_payment | prepare_goal_contribution
   -> ProvenanceGuard: bill must be named by the customer (amount fixed by biller record);
                       goal contribution amount must be stated by the customer
   -> BankingToolbox._stage(): TransactionRequest + PendingTransfer(on_success=ledger callback)
   -> Runtime YES/NO -> FraudAwareExecutionGateway (Layers 1–4 unchanged) -> OTP if required
   -> on_success fires ONLY after the gate reports success (bill marked PAID / goal credited)
```

**Design rule:** specialists may *recommend* moving money (e.g. a top-up from savings to cover a forecast
shortfall) but never stage a transfer for an amount the customer has not stated. The recommendation quotes
the exact sentence for the customer to say; provenance then grounds it in the customer's own words.

**Ledger boundary:** `AgenticLedger` never holds balances. Seeded history (salary, rent, groceries,
subscriptions, bills, one planted overnight anomaly) is posted through `BankingSimulator.transfer`, so
statements, fraud features and insights all agree.

---

## Security Boundary & Trade-Offs

### Simulator-Bypass Security Claim
`FraudAwareExecutionGateway` (inheriting `SecureExecutionGateway`) never invokes simulator state mutation unless authentication, authorization, transaction safety, and fraud gates all evaluate to allow. Even under a worst-case `CompromisedBrain` that attempts to obey hidden instructions inside poisoned payee names or transaction references:
1. `InjectionDetector` flags instruction-like text in inputs and tool outputs.
2. `ProvenanceGuard` rejects any `prepare_transfer` whose recipient or amount did not originate in the customer's own messages.
3. No tool executes a transfer directly; customer `YES` confirmation and `OtpChannel` verification remain outside the model.

### Rule-Based vs. ML Fraud Scoring Trade-Off
- **Verified Default (`RuleBasedFraudScorer`)**: Every risk score is deterministic, reproducible, and accompanied by human-readable point contributions (e.g., new payee `+0.20`, drains account `+0.35`, velocity `+0.15`, zero-balance destination `+0.15`).
- **Optional / Unverified ML (`ModelFraudScorer` / `HybridFraudScorer`)**: Scaffolded to score PaySim-compatible feature vectors and take `max(rules, model)` when `models/fraud_paysim.pkl` is present. Because PaySim is an external synthetic mobile-money dataset requiring Kaggle credentials and is not included in the repository, ML scoring remains optional and unverified.

---

## Explicit Boundaries
| Capability | Current Status | Notes |
|---|---|---|
| **Multi-Factor / Step-Up Auth** | `VERIFIED` | `OtpChannel` protocol (`SimulatedOtpChannel` default; test-only fixed provider in `tests/`) |
| **Transaction Safety & Limits** | `VERIFIED` | Per-tx INR 25k, daily 50k, velocity 3/hr, step-up 10k, tenant-scoped idempotency |
| **Explainable Fraud Gate** | `VERIFIED` | Rules-only default (`RuleBasedFraudScorer`); ML scorer optional & unverified |
| **Conversational Agent & Guards** | `VERIFIED` | `RuleBasedBrain`, `ClaudeBrain` (config + INR 100 budget cap), `InjectionDetector`, `ProvenanceGuard` |
| **CLI & Web Demo Interfaces** | `VERIFIED` | `banking_agent.demo` (CLI) and `banking_agent.web` (stdlib `http.server` Web UI) |
| **Agentic Specialists (Phase 5)** | `VERIFIED` | Coach, Payments, Card Services, Fraud Sentinel over `AgenticLedger` + `InsightEngine` |
| **EVA NetBanking UI (Phase 5)** | `VERIFIED` (HTTP/API) | HDFC-NetBanking-style concept UI; visual layout is not covered by automated tests |
| **Autopay / scheduled execution** | `NOT IMPLEMENTED` | Bills are reminded and paid on request only; no standing mandates execute unattended |
| **Persistent DB / Real Rails** | `NOT IMPLEMENTED` | Intentionally simulated in-memory; no PostgreSQL, FastAPI, or external payment rails |
