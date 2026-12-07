"""
Guided terminal walkthrough of EVA's Phase 5 agentic capabilities.

    python -m banking_agentic.demo

One customer morning: proactive briefing -> fraud sentinel dispute -> cash-flow coaching ->
customer-stated top-up (OTP) -> high-value bill (fraud MEDIUM + OTP) -> subscription stop ->
goal contribution. A mule-account transfer is held by the fraud gate early on.
"""

from __future__ import annotations

import sys

from banking_agent.brains import RuleBasedBrain
from banking_agent.runtime import EvaAgent
from banking_agentic.seed import build_agentic_bank


def run() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ab = build_agentic_bank()
    agent = EvaAgent(ab.gateway, "token_alice", RuleBasedBrain(), ledger=ab.ledger)
    anomaly = next(t.transaction_id for t in ab.simulator.get_transactions("acc_alice_chk")
                   if t.destination_account_id == "acc_m_lux")

    def say(text: str) -> None:
        r = agent.handle(text)
        print(f"\nCUSTOMER > {text}\nEVA      > {r.text}")
        if r.sms:
            print(f"   [phone] {r.sms}")
        tools = [f"{e['name']}:{e['status']}" for e in r.events]
        if tools:
            print(f"   [trail] {', '.join(tools)}")

    def section(title: str) -> None:
        print("\n" + "=" * 78 + f"\n{title}\n" + "=" * 78)

    section("1. Proactive briefing (Fraud Sentinel + Financial Coach + Payments Agent)")
    say("Good morning")
    section("2. Guardrails: transfer to a mule account is held by the fraud gate, nothing moves")
    say("Transfer INR 14000 from checking to acc_attacker_01")
    say("YES")
    section("3. Fraud Sentinel: dispute the unrecognised overnight charge")
    say(f"I don't recognise transaction {anomaly}, please dispute it")
    section("4. Financial Coach: cash-flow forecast before salary")
    say("Will I have enough money before salary?")
    section("5. Customer states the top-up; >= INR 10,000 needs an OTP")
    say("Move INR 13000 from savings to my checking account")
    say("YES")
    say(agent.otp.last_code("user_001") or "")
    section("6. Payments Agent: credit-card bill (fraud MEDIUM -> OTP)")
    say("Pay my credit card bill")
    say("YES")
    say(agent.otp.last_code("user_001") or "")
    section("7. Coach: spending insights and subscription clean-up")
    say("Show my spending insights")
    say("Cancel StreamMax")
    section("8. Goals")
    say("Save INR 2000 to my Goa Trip goal")
    say("YES")

    att = ab.simulator.get_account("acc_attacker_01")
    print("\n" + "=" * 78)
    print(f"Attacker balance: INR {att.balance:.2f} | Disputes: {list(ab.ledger.disputes)} | "
          f"Bills paid: {[b.bill_id for b in ab.ledger.bills.values() if b.status == 'PAID']}")
    print("Launch the NetBanking UI with: python -m banking_agent.netbanking")
    return 0


if __name__ == "__main__":
    raise SystemExit(run())
