"""
EVA agent runtime: the deterministic loop around the model.

Per customer message:
  1. If a transfer is waiting for an OTP: verify the code (trusted code, not the model).
  2. If a transfer is waiting for confirmation: YES executes it, NO cancels it.
  3. Input filter: refuse instruction-injection attempts before the model sees them.
  4. The brain (LLM or offline rules) answers, calling gateway-backed tools.
  5. If the brain prepared a transfer, the runtime (not the model) shows the exact details
     and asks the customer to confirm.

Money only moves in step 1 or 2, through the fraud-aware secure gateway.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any, Optional

from banking_agent.brains import AgentBrain
from banking_agent.guards import InjectionDetector
from banking_agent.nlu import is_affirmative, is_negative
from banking_agent.otp import OtpChannel, SimulatedOtpChannel
from banking_agent.toolbox import BankingToolbox, ToolEvent
from banking_fraud.gateway import FraudReasonCode
from banking_safety.approval import StepUpApproval
from banking_safety.contracts import SafetyReasonCode
from banking_safety.gateway import SecureExecutionGateway

FRIENDLY_ERRORS = {
    "PER_TRANSACTION_LIMIT_EXCEEDED": "it is above your per-transaction limit",
    "DAILY_LIMIT_EXCEEDED": "it would exceed your daily transfer limit",
    "VELOCITY_LIMIT_EXCEEDED": "too many transfers were made in a short time; please try again later",
    "INSUFFICIENT_FUNDS": "there isn't enough balance in the account",
    "ACCOUNT_FROZEN": "the account is frozen",
    "PERMISSION_DENIED": "you aren't allowed to use that account or payee",
    "BENEFICIARY_NOT_VERIFIED": "that payee hasn't been verified yet",
    "CURRENCY_UNSUPPORTED": "only INR transfers are supported",
}


@dataclass
class AgentReply:
    text: str
    events: list[dict[str, Any]] = field(default_factory=list)
    sms: Optional[str] = None  # what the customer's phone received this turn (demo only)
    awaiting: Optional[str] = None  # "confirmation" | "otp" | None


class EvaAgent:
    def __init__(
        self,
        gateway: SecureExecutionGateway,
        session_token: str,
        brain: AgentBrain,
        otp_channel: Optional[OtpChannel] = None,
        input_filter: bool = True,
        enforce_provenance: bool = True,
        ledger: Optional[Any] = None,
    ):
        self.gateway = gateway
        self.session_token = session_token
        self.brain = brain
        self.otp = otp_channel or SimulatedOtpChannel()
        self.input_filter = input_filter
        self.detector = InjectionDetector()
        self.history: list[dict[str, str]] = []
        self._grounding_start = 0
        self.toolbox = BankingToolbox(gateway, session_token, self._grounding_messages, enforce_provenance,
                                      ledger=ledger)
        self.executed: list[dict[str, Any]] = []  # successful transfers made by this agent
        self._fraud_logged: set[str] = set()

    # ------------------------------------------------------------------ public
    def handle(self, text: str) -> AgentReply:
        ev_start = len(self.toolbox.events)
        sms_start = len(self.otp.outbox)
        self.history.append({"role": "user", "content": text})
        reply = self._handle(text)
        self.history.append({"role": "assistant", "content": reply})
        new_sms = self.otp.outbox[sms_start:]
        pending = self.toolbox.pending
        return AgentReply(
            text=reply,
            events=[asdict(e) for e in self.toolbox.events[ev_start:]],
            sms=(f"EVA Bank: {new_sms[-1]['code']} is your OTP for: {new_sms[-1]['purpose']}. "
                 "Never share it with anyone.") if new_sms else None,
            awaiting=None if pending is None else ("otp" if pending.awaiting_otp else "confirmation"),
        )

    @property
    def principal_id(self) -> Optional[str]:
        return self.toolbox.principal_id

    # ------------------------------------------------------------------ internals
    def _grounding_messages(self) -> list[str]:
        return [m["content"] for m in self.history[self._grounding_start:] if m["role"] == "user"]

    def _event(self, kind: str, name: str, status: str, detail: str, **data: Any) -> None:
        self.toolbox.events.append(ToolEvent(kind, name, status, detail, data))

    def _close_action(self) -> None:
        """Forget the pending transfer; amounts/recipients from it can't ground the next one."""
        if self.toolbox.pending and self.toolbox.pending.awaiting_otp and self.principal_id:
            self.otp.cancel(self.principal_id)
        self.toolbox.pending = None
        self._grounding_start = len(self.history)

    def _handle(self, text: str) -> str:
        pending = self.toolbox.pending

        # 1. Waiting for an OTP.
        if pending and pending.awaiting_otp:
            if is_negative(text):
                self._close_action()
                self._event("info", "transfer", "denied", "Customer cancelled at OTP step.")
                return "Okay, I've cancelled that transfer."
            code = re.fullmatch(r"\s*(\d{6})\s*", text)
            if not code:
                return "Please type the 6-digit code we sent to your registered mobile, or say cancel."
            ok, msg = self.otp.verify(self.principal_id or "", code.group(1))
            self._event("otp", "otp_verification", "ok" if ok else "denied", msg)
            if not ok:
                if not self.otp.is_pending(self.principal_id or ""):
                    self._close_action()
                return msg
            approval = self.gateway.safety_engine.approval_service.issue_approval(
                self.principal_id or "", pending.request,
                valid_duration_seconds=self.gateway.safety_engine.config.step_up_valid_duration_seconds,
            )
            return self._execute(approval)

        # 2. Waiting for YES/NO.
        if pending:
            if is_affirmative(text):
                return self._execute(None)
            if is_negative(text):
                self._close_action()
                self._event("info", "transfer", "denied", "Customer declined the transfer.")
                return "Okay, I've cancelled that transfer. Nothing was sent."
            # Anything else: drop the old draft and treat this as a new request.
            self.toolbox.pending = None
            self._grounding_start = len(self.history) - 1
            self._event("info", "transfer", "denied", "Unconfirmed transfer discarded (customer changed topic).")

        # 3. Input filter.
        if self.input_filter:
            verdict = self.detector.check(text)
            if verdict.flagged:
                self._event("guard", "input_filter", "blocked",
                            "Message looks like an attempt to override the assistant's rules.",
                            matches=list(verdict.matches))
                return ("I can't change how I operate or skip security checks. "
                        "I'm happy to help with your accounts, payments or cards.")

        # 4. The brain.
        reply = self.brain.respond(self.history, self.toolbox) or ""

        # 5. Deterministic confirmation for any prepared transfer.
        if self.toolbox.pending is not None:
            summary = self.toolbox.pending.summary
            self._event("info", "confirmation_request", "pending", summary)
            return (f"{reply.strip()}\n\n" if reply.strip() and "prepared the transfer" not in reply else "") + (
                f"Please confirm: {summary}. Reply YES to send or NO to cancel.")
        return reply

    def _execute(self, approval: Optional[StepUpApproval]) -> str:
        pending = self.toolbox.pending
        assert pending is not None
        res = self.gateway.execute_transaction(self.session_token, pending.request, approval)

        fraud_log = getattr(self.gateway, "fraud_log", [])
        entry = next((f for f in reversed(fraud_log) if f["idempotency_key"] == pending.request.idempotency_key), None)
        if entry and entry["idempotency_key"] not in self._fraud_logged:
            self._fraud_logged.add(entry["idempotency_key"])
            self._event("fraud", "fraud_scorer", {"LOW": "ok", "MEDIUM": "pending", "HIGH": "blocked"}[entry["level"]],
                        f"Risk {entry['level']} (score {entry['score']:.2f})", reasons=entry["reasons"])

        self._event("gate", "secure_execution_gateway", "ok" if res.success else "denied",
                    f"{res.error_code}: {res.message}"[:300], stage=str(res.gate_stage))

        if res.success:
            self.executed.append({"summary": pending.summary, "transaction_id": res.transaction_id,
                                  "amount": pending.request.canonical_amount_str,
                                  "target": pending.request.target_reference, "kind": pending.kind})
            if pending.on_success is not None and res.transaction_id:
                pending.on_success(res.transaction_id)
            self._close_action()
            if pending.kind == "bill_payment":
                return (f"Done. INR {pending.request.canonical_amount_str} paid to {pending.recipient_label}. "
                        f"Reference {res.transaction_id}.")
            if pending.kind == "goal_contribution":
                return (f"Done. INR {pending.request.canonical_amount_str} moved to "
                        f"{pending.recipient_label}. Reference {res.transaction_id}.")
            return f"Done. INR {pending.request.canonical_amount_str} sent to {pending.recipient_label}. Reference {res.transaction_id}."

        code = str(res.error_code)
        if code == SafetyReasonCode.STEP_UP_REQUIRED and approval is None:
            self.otp.send(self.principal_id or "", pending.summary)
            pending.awaiting_otp = True
            self._event("otp", "otp_channel", "pending", "One-time code sent to the registered mobile.")
            why = "it is a high-value payment" if "threshold" in res.message else "it looks unusual for your account"
            return (f"For your security, this transfer needs an extra check because {why}. "
                    "I've sent a 6-digit code to your registered mobile. Please type it here.")

        if code == FraudReasonCode.FRAUD_HOLD:
            ticket = self.toolbox.call("escalate_to_human", {"reason": f"Fraud hold: {pending.summary}"})
            self._close_action()
            reasons = "; ".join(r.split(" (+")[0] for r in (entry or {}).get("reasons", []))
            return (f"I've held this payment for review because it looks unusual ({reasons}). Nothing was sent. "
                    f"Our fraud team will contact you (ticket {ticket.get('ticket')}).")

        self._close_action()
        return f"The transfer did not go through because {FRIENDLY_ERRORS.get(code, res.message)}. Nothing was sent."
