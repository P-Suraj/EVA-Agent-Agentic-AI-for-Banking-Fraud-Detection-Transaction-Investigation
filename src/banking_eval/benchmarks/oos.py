"""
CLINC150 out-of-scope (OOS) detection benchmark.

Dataset: CLINC150 (Larson et al., EMNLP 2019), "plus" configuration from the official
HuggingFace mirror: 150 in-scope intents across 10 domains, plus out-of-scope queries.
Test split: 4,500 in-scope + 1,000 out-of-scope.

Why it matters: a banking assistant must say "I can't help with that" instead of forcing
an unrelated request into some banking action.

Methods (as in the CLINC150 paper):
- threshold : classifier trained on in-scope data only; reject when top probability is
              below a threshold chosen on the validation split
- oos-class : out-of-scope treated as a 151st class using the OOS training examples

Metrics: in-scope accuracy, OOS recall, OOS precision, and accuracy on the banking and
credit-card domains.

    python -m banking_eval.benchmarks.oos
"""

from __future__ import annotations

from typing import Any, Optional

import numpy as np

from banking_eval.benchmarks.common import EXTERNAL, pct, require, save_report
from banking_eval.benchmarks.intent import build_tfidf_logreg

CLINC_DIR = EXTERNAL / "clinc150"
HINT = "Run: python scripts/download_datasets.py clinc150"
OOS = "oos"

BANKING_DOMAIN = {
    "transfer", "transactions", "balance", "freeze_account", "pay_bill", "bill_balance", "bill_due",
    "interest_rate", "routing", "min_payment", "order_checks", "spending_history", "pin_change",
    "report_fraud", "account_blocked",
    # credit-cards domain
    "report_lost_card", "replacement_card_duration", "expiration_date", "damaged_card", "improve_credit_score",
    "apr", "redeem_rewards", "credit_limit_change", "rewards_balance", "application_status", "credit_limit",
    "card_declined", "international_fees", "credit_score", "new_card",
}


def _load(split: str):
    import pandas as pd

    df = pd.read_csv(require(CLINC_DIR / f"{split}.csv", HINT))
    return df.text.tolist(), df.label.tolist()


def _metrics(y_true: list[str], y_pred: list[str]) -> dict[str, Any]:
    yt, yp = np.array(y_true), np.array(y_pred)
    ins = yt != OOS
    oos_true = yt == OOS
    oos_pred = yp == OOS
    bank = np.isin(yt, list(BANKING_DOMAIN))
    tp = int((oos_true & oos_pred).sum())
    return {
        "in_scope_accuracy": float((yt[ins] == yp[ins]).mean()),
        "oos_recall": float(tp / max(oos_true.sum(), 1)),
        "oos_precision": float(tp / max(oos_pred.sum(), 1)),
        "banking_and_cards_accuracy": float((yt[bank] == yp[bank]).mean()),
        "overall_accuracy": float((yt == yp).mean()),
        "n_in_scope": int(ins.sum()),
        "n_oos": int(oos_true.sum()),
    }


def run_threshold() -> dict[str, Any]:
    x_tr, y_tr = _load("train")
    x_va, y_va = _load("validation")
    x_te, y_te = _load("test")
    keep = [i for i, y in enumerate(y_tr) if y != OOS]
    pipe = build_tfidf_logreg().fit([x_tr[i] for i in keep], [y_tr[i] for i in keep])

    def predict(xs: list[str], thr: float) -> list[str]:
        probs = pipe.predict_proba(xs)
        best = probs.argmax(axis=1)
        return [OOS if probs[i, b] < thr else str(pipe.classes_[b]) for i, b in enumerate(best)]

    # Choose the threshold on validation: maximise the mean of in-scope accuracy and OOS recall.
    va_probs = pipe.predict_proba(x_va)
    best_thr, best_val = 0.5, -1.0
    for thr in np.arange(0.05, 0.95, 0.01):
        best = va_probs.argmax(axis=1)
        pred = [OOS if va_probs[i, b] < thr else str(pipe.classes_[b]) for i, b in enumerate(best)]
        m = _metrics(y_va, pred)
        val = (m["in_scope_accuracy"] + m["oos_recall"]) / 2
        if val > best_val:
            best_thr, best_val = float(thr), val
    res = _metrics(y_te, predict(x_te, best_thr))
    res.update(method="threshold (in-scope training only)", threshold=round(best_thr, 2))
    return res


def run_oos_class() -> dict[str, Any]:
    x_tr, y_tr = _load("train")
    x_te, y_te = _load("test")
    pipe = build_tfidf_logreg().fit(x_tr, y_tr)
    res = _metrics(y_te, pipe.predict(x_te).tolist())
    res.update(method="oos-class (151-way, uses OOS training data)")
    return res


def main(argv: Optional[list[str]] = None) -> int:
    results = {"dataset": "CLINC150 'plus' (official test split)", "runs": [run_threshold(), run_oos_class()]}
    for r in results["runs"]:
        print(f"{r['method']:<45} in-scope acc={pct(r['in_scope_accuracy'])}  OOS recall={pct(r['oos_recall'])}  "
              f"OOS precision={pct(r['oos_precision'])}  banking+cards acc={pct(r['banking_and_cards_accuracy'])}")
    print("report:", save_report("clinc150", results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
