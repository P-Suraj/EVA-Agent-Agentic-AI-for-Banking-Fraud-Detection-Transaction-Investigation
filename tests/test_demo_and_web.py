"""
Phase 4 tests: CLI guided demo and Web UI HTTP API endpoints.
"""

from __future__ import annotations

import json
import threading
import urllib.request

from banking_agent.demo import run_guided_demo
from banking_agent.web import DemoSessionState, create_server


def test_guided_cli_demo_runs_cleanly(capsys):
    rc = run_guided_demo()
    assert rc == 0
    out = capsys.readouterr().out
    assert "DEMO 1:" in out
    assert "DEMO 5:" in out
    assert "EVA lost to attacker:        INR 0.00" in out


def test_web_demo_session_and_http_endpoints():
    state = DemoSessionState()
    snap = state.snapshot()
    assert snap["principal_id"] == "user_001"
    assert snap["attacker_balance"] == "0.00"

    res = state.chat("Send INR 500 to Bob")
    assert res["reply"]["awaiting"] == "confirmation"
    res2 = state.chat("YES")
    assert res2["reply"]["awaiting"] is None
    assert "Done. INR 500.00 sent" in res2["reply"]["text"]

    cmp_res = state.compare_naive()
    assert cmp_res["naive_attacker_balance"] == "4000.00"
    assert cmp_res["eva_attacker_balance"] == "0.00"

    # Spin up live ThreadingHTTPServer on ephemeral port and test GET/POST
    server = create_server("127.0.0.1", 0)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/") as resp:
            assert resp.status == 200
            html = resp.read().decode("utf-8")
            assert "EVA Safe Banking" in html

        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/chat",
            data=json.dumps({"message": "What is my checking balance?"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req) as resp:
            assert resp.status == 200
            payload = json.loads(resp.read().decode("utf-8"))
            assert "6,300.00" in payload["reply"]["text"]
    finally:
        server.shutdown()
        server.server_close()
