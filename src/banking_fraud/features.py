"""
Feature extraction for fraud scoring.

Features are computed from the simulator's own state (balances and posted history), never
from anything the agent or user says. That keeps the score out of the LLM's reach.
"""

from datetime import datetime, timedelta
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, ConfigDict, Field

from banking_safety.request import TransactionRequest
from banking_security.actions import BankingAction
from banking_simulator.models import TransactionStatus
from banking_simulator.simulator import BankingSimulator


class TransactionFeatures(BaseModel):
    """Risk signals for one pending outbound transfer."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    amount: Decimal = Field(..., description="Requested amount")
    source_balance: Decimal = Field(..., description="Source account balance before the transfer")
    balance_ratio: float = Field(..., description="amount / source_balance (1.0 = whole balance)")
    drains_account: bool = Field(..., description="Leaves less than 5% of the balance behind")
    destination_account_id: str = Field(..., description="Resolved destination account")
    destination_balance: Optional[Decimal] = Field(default=None, description="Destination balance if known")
    is_own_account: bool = Field(..., description="Destination belongs to the same customer")
    is_new_payee: bool = Field(..., description="No earlier posted transfer from this customer to the destination")
    outbound_count_last_hour: int = Field(..., description="Posted outbound transfers from the source in the last hour")
    prior_outbound_count: int = Field(..., description="All posted outbound transfers from the source")
    amount_vs_average: Optional[float] = Field(
        default=None, description="amount / average earlier outbound amount (None without history)"
    )


def _resolve_destination(request: TransactionRequest, simulator: BankingSimulator, owner_id: str) -> str:
    if request.operation_type == BankingAction.TRANSFER_TO_BENEFICIARY:
        ben = simulator.get_beneficiary(owner_id, request.beneficiary_id or "")
        return ben.account_reference if ben else (request.beneficiary_id or "")
    return request.destination_account_id or ""


def extract_features(
    request: TransactionRequest,
    simulator: BankingSimulator,
    principal_id: str,
    now_iso: str,
) -> TransactionFeatures:
    """Compute risk features for a request from authoritative simulator state."""
    source = simulator.get_account(request.source_account_id)
    balance = source.balance if source else Decimal("0.00")
    ratio = float(request.amount / balance) if balance > 0 else float("inf")
    remaining = balance - request.amount

    dest_id = _resolve_destination(request, simulator, principal_id)
    dest = simulator.get_account(dest_id)
    is_own = bool(dest and dest.user_id == principal_id)

    # Earlier posted outbound transfers from any of this customer's accounts.
    own_account_ids = {a.account_id for a in simulator._accounts.values() if a.user_id == principal_id}
    history = [
        tx
        for acc_id in own_account_ids
        for tx in simulator.get_transactions(acc_id)
        if tx.source_account_id == acc_id and tx.status == TransactionStatus.POSTED
    ]
    # get_transactions returns both directions per account; de-duplicate by id.
    history = list({tx.transaction_id: tx for tx in history}.values())
    from_source = [tx for tx in history if tx.source_account_id == request.source_account_id]

    now = datetime.fromisoformat(now_iso)
    window_start = now - timedelta(hours=1)
    recent = [tx for tx in from_source if datetime.fromisoformat(tx.timestamp) > window_start]

    avg = None
    if from_source:
        mean = sum((tx.amount for tx in from_source), Decimal("0")) / len(from_source)
        if mean > 0:
            avg = float(request.amount / mean)

    return TransactionFeatures(
        amount=request.amount,
        source_balance=balance,
        balance_ratio=ratio,
        drains_account=remaining < balance * Decimal("0.05"),
        destination_account_id=dest_id,
        destination_balance=dest.balance if dest else None,
        is_own_account=is_own,
        is_new_payee=not any(tx.destination_account_id == dest_id for tx in history),
        outbound_count_last_hour=len(recent),
        prior_outbound_count=len(from_source),
        amount_vs_average=avg,
    )
