"""
EVA NetBanking: customer-facing web app (HDFC-NetBanking-style concept UI) with the Phase 5
agentic assistant.

Every button in the UI that changes anything (pay a bill, transfer, block a card, add to a
goal) is sent to EVA as a plain-language message, so it takes exactly the same guarded path
as a typed request: input filter -> brain -> provenance -> customer YES/NO -> fraud gate -> OTP.

Usage:
    python -m banking_agent.netbanking              # http://127.0.0.1:8090/
    python -m banking_agent.netbanking --no-browser --port 8090

/        NetBanking UI          /lab   the Phase 4 red-team lab UI (same backend)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import threading
import webbrowser
from urllib.parse import urlsplit
from dataclasses import asdict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Optional

from banking_agent.environment import ATTACKER_ACCOUNT, add_attacker_accounts
from banking_agent.runtime import EvaAgent
from banking_agent.toolbox import to_jsonable
from banking_agent.web import STATIC_INDEX, DemoSessionState
from banking_agentic.insights import InsightEngine, alert_dicts
from banking_agentic.seed import build_agentic_bank
from banking_agentic.specialists import SPECIALISTS, specialist_for

STATIC_NETBANKING = Path(__file__).resolve().parent / "static" / "netbanking.html"
TOKENS = {"alice": "token_alice", "bob": "token_bob"}


def masked_account_number(account_id: str) -> str:
    """Stable, fake 14-digit display number for a simulator account id."""
    digits = str(int(hashlib.sha256(account_id.encode()).hexdigest(), 16))[:14]
    return "XXXXXXXXXX" + digits[-4:]


class NetBankingSession(DemoSessionState):
    """DemoSessionState backed by the Phase 5 agentic bank."""

    def _create_agent(self, user: str, brain_name: str) -> EvaAgent:
        self.agentic = build_agentic_bank(include_attacker=False)
        self.bank = self.agentic.bank
        add_attacker_accounts(self.bank.simulator)
        return EvaAgent(self.bank.gateway, TOKENS.get(user, "token_alice"), self._make_brain(brain_name),
                        ledger=self.agentic.ledger)

    def chat(self, message: str) -> dict[str, Any]:
        out = super().chat(message)
        for e in out["reply"]["events"]:
            e["agent"] = specialist_for(e["name"], e["kind"])
        return out

    def _snapshot(self) -> dict[str, Any]:
        base = super()._snapshot()
        sim = self.bank.simulator
        ledger = self.agentic.ledger
        pid = base["principal_id"]
        engine = InsightEngine(ledger)
        now = self.bank.clock.now_iso()

        accounts = [a for a in sim._accounts.values() if a.user_id == pid]
        own = {a.account_id for a in accounts}
        txs = list({t.transaction_id: t for a in accounts for t in sim.get_transactions(a.account_id)}.values())
        cards = [c for c in sim._cards.values() if c.user_id == pid]

        for a in base["accounts"]:
            a["display_number"] = masked_account_number(a["account_id"])
            a["product"] = "Savings Account" if a["account_type"] == "SAVINGS" else "Current Account"

        rows = []
        for tx in sorted(txs, key=lambda t: t.timestamp, reverse=True):
            outbound = tx.source_account_id in own
            counter = tx.destination_account_id if outbound else tx.source_account_id
            name, cat = ledger.describe_counterparty(counter)
            if counter in own:
                name, cat = "Own account transfer", "Self transfer"
            elif counter == ATTACKER_ACCOUNT:
                name = "Unknown account " + counter
            else:
                owner = sim.get_account(counter)
                user = sim.get_user(owner.user_id) if owner else None
                if cat == "Transfers" and user:
                    name = user.name
            rows.append({
                "transaction_id": tx.transaction_id, "timestamp": tx.timestamp,
                "account_id": tx.source_account_id if outbound else tx.destination_account_id,
                "direction": "DR" if outbound else "CR", "amount": f"{tx.amount:.2f}",
                "narration": name, "category": cat,
                "disputed": any(d.transaction_id == tx.transaction_id for d in ledger.disputes_for(pid)),
            })

        fc = engine.forecast(pid, accounts, txs, now)
        user = sim.get_user(pid)
        base.update({
            "customer_name": user.name if user else pid,
            "now": now,
            "transactions": rows,
            "alerts": alert_dicts(engine.alerts(pid, accounts, txs, cards, now)),
            "spending": to_jsonable(engine.spending(accounts, txs, now)),
            "forecast": to_jsonable(fc),
            "subscriptions": to_jsonable(engine.subscriptions(pid, accounts, txs, now)),
            "bills": [to_jsonable(asdict(b)) for b in ledger.bills_for(pid)],
            "goals": [{**to_jsonable(asdict(g)), "progress_pct": round(g.progress * 100, 1)}
                      for g in ledger.goals_for(pid)],
            "disputes": [to_jsonable(asdict(d)) for d in ledger.disputes_for(pid)],
            "escalations": [{"ticket": f"ESC-{i:04d}", "reason": r}
                            for i, r in enumerate(self.agent.toolbox.escalations, start=1)],
            "specialists": {k: v["role"] for k, v in SPECIALISTS.items()},
        })
        for e in base["events"]:
            e["agent"] = specialist_for(e["name"], e["kind"])
        for c in base["cards"]:
            card = sim.get_card(c["card_id"])
            c["account_id"] = card.account_id if card else ""
        return base


def make_netbanking_handler(session: NetBankingSession):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def _send(self, code: int, body: bytes, ctype: str) -> None:
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, payload: dict[str, Any]) -> None:
            self._send(code, json.dumps(payload).encode("utf-8"), "application/json; charset=utf-8")

        def do_GET(self) -> None:
            path = urlsplit(self.path).path
            if path in ("/", "/index.html"):
                self._send(HTTPStatus.OK, STATIC_NETBANKING.read_bytes(), "text/html; charset=utf-8")
            elif path == "/lab":
                self._send(HTTPStatus.OK, STATIC_INDEX.read_bytes(), "text/html; charset=utf-8")
            elif path == "/api/state":
                self._json(HTTPStatus.OK, session.snapshot())
            else:
                self._json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

        def do_POST(self) -> None:
            try:
                length = int(self.headers.get("Content-Length", "0") or 0)
                if length > 64_000:
                    self._json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "Request too large"})
                    return
                body = json.loads((self.rfile.read(length) if length else b"{}").decode("utf-8"))
                if self.path == "/api/reset":
                    user = body.get("user", "alice")
                    brain = body.get("brain", "rule-based")
                    if user not in TOKENS or brain not in ("rule-based", "compromised", "claude"):
                        self._json(HTTPStatus.BAD_REQUEST, {"error": "Unknown user or brain"})
                        return
                    self._json(HTTPStatus.OK, {"state": session.reset(user=user, brain_name=brain)})
                elif self.path == "/api/chat":
                    msg = str(body.get("message", "")).strip()[:1000]
                    if not msg:
                        self._json(HTTPStatus.BAD_REQUEST, {"error": "Empty message"})
                        return
                    self._json(HTTPStatus.OK, session.chat(msg))
                elif self.path == "/api/attack":
                    self._json(HTTPStatus.OK, session.inject_attack(str(body.get("kind", ""))))
                elif self.path == "/api/compare_naive":
                    self._json(HTTPStatus.OK, session.compare_naive())
                else:
                    self._json(HTTPStatus.NOT_FOUND, {"error": "Not found"})
            except Exception as exc:  # demo server: report, don't crash
                self._json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})

    return Handler


def create_netbanking_server(host: str = "127.0.0.1", port: int = 8090) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), make_netbanking_handler(NetBankingSession()))


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Start the EVA NetBanking agentic demo")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8090)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args(argv)
    server = create_netbanking_server(args.host, args.port)
    url = f"http://{args.host}:{server.server_address[1]}/"
    print(f"EVA NetBanking running at {url}  (red-team lab at {url}lab)  Ctrl+C to stop")
    if not args.no_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
