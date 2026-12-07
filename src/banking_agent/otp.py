"""
Simulated out-of-band OTP channel (stands in for an SMS to the registered mobile).

Trusted code only. The agent's model never sees the code; the customer reads it from the
"SMS" and types it back. Codes are generated from a seeded RNG so tests are reproducible.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Optional, Protocol


class OtpChannel(Protocol):
    """Interface for out-of-band OTP delivery and verification."""

    outbox: list[dict]

    def send(self, principal_id: str, purpose: str) -> None: ...

    def last_code(self, principal_id: str) -> Optional[str]: ...

    def verify(self, principal_id: str, code: str) -> tuple[bool, str]: ...

    def is_pending(self, principal_id: str) -> bool: ...

    def cancel(self, principal_id: str) -> None: ...


@dataclass
class SimulatedOtpChannel:
    seed: int = 7
    max_attempts: int = 3
    outbox: list[dict] = field(default_factory=list)  # what the customer's phone "received"
    _rng: random.Random = field(init=False, repr=False)
    _active: dict[str, dict] = field(default_factory=dict, init=False, repr=False)

    def __post_init__(self) -> None:
        self._rng = random.Random(self.seed)

    def send(self, principal_id: str, purpose: str) -> None:
        code = f"{self._rng.randint(0, 999999):06d}"
        self._active[principal_id] = {"code": code, "attempts": 0}
        self.outbox.append({"to": principal_id, "code": code, "purpose": purpose})

    def last_code(self, principal_id: str) -> str | None:
        """Test/demo helper: what the customer's phone shows."""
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
