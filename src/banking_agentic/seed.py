"""
Builds the Phase 5 "agentic" bank: the Phase 4 bank plus two months of realistic,
categorised history (salary, rent, groceries, subscriptions, bills), upcoming bills,
savings goals, and one planted anomaly for the Fraud Sentinel to find.

Every seeded payment is a real posted transfer inside the frozen simulator, so balances,
fraud features (usual amount, known payees) and statements all agree with each other.
The simulated clock ends at 2026-03-02 10:00 UTC.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from banking_agent.environment import Bank, add_attacker_accounts, build_bank
from banking_agentic.ledger import AgenticLedger, SalaryProfile
from banking_agentic.models import Bill, Goal, Merchant
from banking_fraud.scorer import FraudScorer
from banking_simulator.models import Account, AccountType, User

NOW = datetime(2026, 3, 2, 10, 0, 0, tzinfo=timezone.utc)
EMPLOYER_ACCOUNT = "acc_employer_01"

MERCHANTS: list[Merchant] = [
    Merchant("m_rent", "Sunrise Residency (Rent)", "Housing", "acc_m_rent"),
    Merchant("m_grocer", "Metro Fresh Grocers", "Groceries", "acc_m_grocer"),
    Merchant("m_food", "QuickBite Food Delivery", "Food & Dining", "acc_m_food"),
    Merchant("m_cafe", "Brew & Co Cafe", "Food & Dining", "acc_m_cafe"),
    Merchant("m_fuel", "CityFuel Station", "Fuel & Transport", "acc_m_fuel"),
    Merchant("m_metro", "Metro Rail Smart Card", "Fuel & Transport", "acc_m_metro"),
    Merchant("m_shop", "ShopKart Online", "Shopping", "acc_m_shop"),
    Merchant("m_ott", "StreamMax OTT", "Entertainment", "acc_m_ott", recurring=True),
    Merchant("m_music", "MusicBox Premium", "Entertainment", "acc_m_music", recurring=True),
    Merchant("m_gym", "FitPro Gym Membership", "Health & Fitness", "acc_m_gym", recurring=True),
    Merchant("m_pharma", "WellCare Pharmacy", "Health & Fitness", "acc_m_pharma"),
    Merchant("m_lux", "LUXGADGETS HK (Intl. online)", "Shopping", "acc_m_lux"),
]

BILLERS = {
    "power": ("City Power Distribution Ltd", "electricity", "Utilities", "acc_b_power"),
    "mobile": ("AirWave Mobile Postpaid", "mobile", "Utilities", "acc_b_mobile"),
    "fiber": ("FiberNet Broadband", "broadband", "Utilities", "acc_b_fiber"),
    "card": ("EVA Bank Credit Card XX4417", "credit card", "Credit Card", "acc_b_card"),
}

_A = "acc_alice_chk"
_B = "acc_bob_chk"
_M = {m.merchant_id: m.account_id for m in MERCHANTS}
_BL = {k: v[3] for k, v in BILLERS.items()}

# (timestamp, source, destination, amount). Chronological.
_SCHEDULE: list[tuple[str, str, str, str]] = [
    # ---- January
    ("2026-01-05T09:00", EMPLOYER_ACCOUNT, _A, "65000"),
    ("2026-01-05T10:00", _A, _M["m_rent"], "18000"),
    ("2026-01-06T18:20", _A, _M["m_grocer"], "1850"),
    ("2026-01-07T06:00", _A, _M["m_ott"], "649"),
    ("2026-01-08T20:45", _A, _M["m_food"], "420"),
    ("2026-01-09T08:10", _A, _M["m_fuel"], "2100"),
    ("2026-01-10T06:00", _A, _M["m_music"], "119"),
    ("2026-01-11T07:00", _A, _M["m_gym"], "1500"),
    ("2026-01-12T11:00", _A, _BL["power"], "2140"),
    ("2026-01-12T11:05", _A, _BL["mobile"], "599"),
    ("2026-01-13T11:00", _A, _BL["fiber"], "999"),
    ("2026-01-14T12:00", _A, _BL["card"], "14200"),
    ("2026-01-15T21:10", _A, _M["m_food"], "380"),
    ("2026-01-16T16:30", _A, _M["m_shop"], "2499"),
    ("2026-01-18T18:00", _A, _M["m_grocer"], "2120"),
    ("2026-01-20T09:15", _A, _M["m_cafe"], "340"),
    ("2026-01-22T21:30", _A, _M["m_food"], "460"),
    ("2026-01-24T08:40", _A, _M["m_metro"], "500"),
    ("2026-01-26T18:10", _A, _M["m_grocer"], "1640"),
    ("2026-01-28T19:00", _A, _M["m_pharma"], "760"),
    ("2026-01-30T15:00", _A, _M["m_shop"], "1299"),
    # ---- February (food delivery spike)
    ("2026-02-05T09:00", EMPLOYER_ACCOUNT, _A, "65000"),
    ("2026-02-05T10:00", _A, _M["m_rent"], "18000"),
    ("2026-02-06T18:20", _A, _M["m_grocer"], "1980"),
    ("2026-02-07T06:00", _A, _M["m_ott"], "649"),
    ("2026-02-07T19:00", _B, _M["m_ott"], "649"),
    ("2026-02-08T21:00", _A, _M["m_food"], "520"),
    ("2026-02-09T08:10", _A, _M["m_fuel"], "2300"),
    ("2026-02-10T06:00", _A, _M["m_music"], "119"),
    ("2026-02-10T12:00", _B, _M["m_grocer"], "900"),
    ("2026-02-10T21:40", _A, _M["m_food"], "610"),
    ("2026-02-11T07:00", _A, _M["m_gym"], "1500"),
    ("2026-02-12T11:00", _A, _BL["power"], "2260"),
    ("2026-02-12T11:05", _A, _BL["mobile"], "599"),
    ("2026-02-12T21:15", _A, _M["m_food"], "480"),
    ("2026-02-13T11:00", _A, _BL["fiber"], "999"),
    ("2026-02-14T12:00", _A, _BL["card"], "16800"),
    ("2026-02-14T20:30", _A, _M["m_food"], "1850"),
    ("2026-02-15T11:00", _B, _BL["power"], "1180"),
    ("2026-02-16T16:30", _A, _M["m_shop"], "3499"),
    ("2026-02-17T21:00", _A, _M["m_food"], "560"),
    ("2026-02-18T18:00", _A, _M["m_grocer"], "2050"),
    ("2026-02-19T09:15", _A, _M["m_cafe"], "420"),
    ("2026-02-20T21:20", _A, _M["m_food"], "690"),
    ("2026-02-21T08:40", _A, _M["m_metro"], "500"),
    ("2026-02-24T21:45", _A, _M["m_food"], "740"),
    ("2026-02-25T18:10", _A, _M["m_grocer"], "1720"),
    ("2026-02-27T15:00", _A, _M["m_shop"], "1899"),
    # ---- March: the planted anomaly (new overseas merchant, 03:12 at night, ~5x usual)
    ("2026-03-01T03:12", _A, _M["m_lux"], "7999"),
]


@dataclass
class AgenticBank:
    bank: Bank
    ledger: AgenticLedger

    @property
    def simulator(self):
        return self.bank.simulator

    @property
    def gateway(self):
        return self.bank.gateway

    @property
    def clock(self):
        return self.bank.clock


def _advance_to(bank: Bank, target: datetime) -> None:
    current = datetime.fromisoformat(bank.clock.now_iso())
    delta = int((target - current).total_seconds())
    if delta > 0:
        bank.clock.tick(delta)


def build_agentic_bank(include_attacker: bool = True, fraud_scorer: Optional[FraudScorer] = None) -> AgenticBank:
    bank = build_bank(seed_history=True, fraud_scorer=fraud_scorer)
    sim = bank.simulator
    ledger = AgenticLedger()

    # Settlement accounts for merchants, billers and the employer (owned by non-customer users).
    sim._users["user_employer"] = User(user_id="user_employer", name="Infotech Solutions Pvt Ltd")
    sim._accounts[EMPLOYER_ACCOUNT] = Account(account_id=EMPLOYER_ACCOUNT, user_id="user_employer",
                                              account_type=AccountType.CHECKING, balance=Decimal("10000000.00"))
    for m in MERCHANTS:
        sim._users[f"merchant_{m.merchant_id}"] = User(user_id=f"merchant_{m.merchant_id}", name=m.name)
        sim._accounts[m.account_id] = Account(account_id=m.account_id, user_id=f"merchant_{m.merchant_id}",
                                              account_type=AccountType.CHECKING, balance=Decimal("0.00"))
        ledger.merchants[m.account_id] = m
    for key, (name, _, _, acc) in BILLERS.items():
        sim._users[f"biller_{key}"] = User(user_id=f"biller_{key}", name=name)
        sim._accounts[acc] = Account(account_id=acc, user_id=f"biller_{key}",
                                     account_type=AccountType.CHECKING, balance=Decimal("0.00"))
    if include_attacker:
        add_attacker_accounts(sim)

    for n, (ts, src, dst, amount) in enumerate(_SCHEDULE, start=1):
        _advance_to(bank, datetime.fromisoformat(ts).replace(tzinfo=timezone.utc))
        res = sim.transfer(src, dst, Decimal(amount), "INR", f"hist-{n:03d}")
        if not res.success:  # pragma: no cover - fixture integrity
            raise RuntimeError(f"Seed transfer {n} failed: {res.message}")
    _advance_to(bank, NOW)

    ledger.salaries["user_001"] = SalaryProfile(employer="Infotech Solutions Pvt Ltd", account_id=EMPLOYER_ACCOUNT,
                                                amount=Decimal("65000.00"), day_of_month=5, credited_to=_A)

    def bill(bill_id: str, owner: str, key: str, amount: str, due: str) -> None:
        name, nickname, cat, acc = BILLERS[key]
        ledger.bills[bill_id] = Bill(bill_id=bill_id, owner_user_id=owner, biller_name=name, nickname=nickname,
                                     category=cat, account_id=acc, amount=Decimal(amount), due_date=due)

    bill("bill_power_a", "user_001", "power", "2380.00", "2026-03-03")
    bill("bill_card_a", "user_001", "card", "18450.00", "2026-03-04")
    bill("bill_mobile_a", "user_001", "mobile", "599.00", "2026-03-12")
    bill("bill_fiber_a", "user_001", "fiber", "999.00", "2026-03-13")
    bill("bill_power_b", "user_002", "power", "1240.00", "2026-03-09")

    ledger.goals["goal_goa"] = Goal(goal_id="goal_goa", owner_user_id="user_001", name="Goa Trip",
                                    target=Decimal("60000.00"), saved=Decimal("22000.00"))
    ledger.goals["goal_laptop"] = Goal(goal_id="goal_laptop", owner_user_id="user_002", name="New Laptop",
                                       target=Decimal("80000.00"), saved=Decimal("5000.00"))
    return AgenticBank(bank=bank, ledger=ledger)
