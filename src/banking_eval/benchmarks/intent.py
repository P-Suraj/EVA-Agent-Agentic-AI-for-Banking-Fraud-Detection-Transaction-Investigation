"""
BANKING77 intent classification benchmark.

Dataset: PolyAI BANKING77 (Casanueva et al., 2020). 10,003 train / 3,080 test customer
queries across 77 fine-grained banking intents. Official train/test split.

Classifiers:
- tfidf-logreg : word + character TF-IDF with logistic regression (offline, seconds to train)
- claude       : zero-shot Claude classification (needs an API key; use --llm, --limit N)

Also reports "capability routing" accuracy: each of the 77 intents is mapped to one of 8
workflows the agent can route to, and we score whether the predicted intent lands in the
right workflow.

    python -m banking_eval.benchmarks.intent [--llm] [--limit 500]
"""

from __future__ import annotations

import argparse
import pickle
import time
from collections import Counter
from pathlib import Path
from typing import Any, Optional

from banking_eval.benchmarks.common import EXTERNAL, MODELS, pct, require, save_report

BANKING77_DIR = EXTERNAL / "banking77"
MODEL_PATH = MODELS / "banking77_intent.pkl"
HINT = "Run: python scripts/download_datasets.py banking77"

# Each BANKING77 intent -> the agent workflow that should handle it.
CAPABILITY_MAP: dict[str, str] = {}
_GROUPS = {
    "CARD_SECURITY": ["lost_or_stolen_card", "compromised_card", "card_swallowed", "lost_or_stolen_phone",
                      "pin_blocked"],
    "SUSPICIOUS_ACTIVITY": ["card_payment_not_recognised", "cash_withdrawal_not_recognised",
                            "direct_debit_payment_not_recognised", "transaction_charged_twice",
                            "extra_charge_on_statement", "wrong_amount_of_cash_received", "request_refund",
                            "Refund_not_showing_up", "reverted_card_payment?"],
    "TRANSFERS": ["beneficiary_not_allowed", "cancel_transfer", "declined_transfer", "failed_transfer",
                  "pending_transfer", "transfer_into_account", "transfer_not_received_by_recipient",
                  "transfer_timing", "transfer_fee_charged", "receiving_money",
                  "balance_not_updated_after_bank_transfer"],
    "CARD_SERVICES": ["activate_my_card", "apple_pay_or_google_pay", "card_about_to_expire", "card_acceptance",
                      "card_arrival", "card_delivery_estimate", "card_linking", "card_not_working",
                      "change_pin", "contactless_not_working", "declined_card_payment", "disposable_card_limits",
                      "get_disposable_virtual_card", "get_physical_card", "getting_spare_card",
                      "getting_virtual_card", "order_physical_card", "pending_card_payment",
                      "virtual_card_not_working", "visa_or_mastercard", "supported_cards_and_currencies",
                      "card_payment_fee_charged"],
    "TOP_UP": ["automatic_top_up", "pending_top_up", "top_up_by_bank_transfer_charge", "top_up_by_card_charge",
               "top_up_by_cash_or_cheque", "top_up_failed", "top_up_limits", "top_up_reverted",
               "topping_up_by_card", "verify_top_up", "balance_not_updated_after_cheque_or_cash_deposit"],
    "CASH_AND_ATM": ["atm_support", "cash_withdrawal_charge", "declined_cash_withdrawal",
                     "pending_cash_withdrawal", "wrong_exchange_rate_for_cash_withdrawal"],
    "FX_AND_FEES": ["card_payment_wrong_exchange_rate", "exchange_charge", "exchange_rate", "exchange_via_app",
                    "fiat_currency_support", "country_support"],
    "ACCOUNT_AND_IDENTITY": ["age_limit", "edit_personal_details", "passcode_forgotten", "terminate_account",
                             "unable_to_verify_identity", "verify_my_identity", "verify_source_of_funds",
                             "why_verify_identity"],
}
for _cap, _labels in _GROUPS.items():
    for _label in _labels:
        CAPABILITY_MAP[_label] = _cap


def load_banking77() -> tuple[list[str], list[str], list[str], list[str]]:
    import pandas as pd

    tr = pd.read_csv(require(BANKING77_DIR / "train.csv", HINT))
    te = pd.read_csv(require(BANKING77_DIR / "test.csv", HINT))
    return tr.text.tolist(), tr.label.tolist(), te.text.tolist(), te.label.tolist()


def build_tfidf_logreg():
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline, make_union

    features = make_union(
        TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True),
        TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True, min_df=2),
    )
    return make_pipeline(features, LogisticRegression(C=20, max_iter=3000))


class IntentModel:
    """Trained BANKING77 classifier used by the offline agent for support questions."""

    def __init__(self, pipeline, min_confidence: float = 0.35):
        self.pipeline = pipeline
        self.min_confidence = min_confidence

    def predict_one(self, text: str) -> Optional[str]:
        probs = self.pipeline.predict_proba([text])[0]
        best = probs.argmax()
        if probs[best] < self.min_confidence:
            return None
        return str(self.pipeline.classes_[best])

    @classmethod
    def load(cls, path: Path = MODEL_PATH) -> Optional["IntentModel"]:
        # Only load files produced locally by this module (pickle runs code on load).
        if not path.exists():
            return None
        with path.open("rb") as f:
            return cls(pickle.load(f)["pipeline"])


def macro_f1(y_true: list[str], y_pred: list[str]) -> float:
    from sklearn.metrics import f1_score

    return float(f1_score(y_true, y_pred, average="macro"))


def score(y_true: list[str], y_pred: list[str]) -> dict[str, Any]:
    from sklearn.metrics import accuracy_score

    cap_true = [CAPABILITY_MAP.get(y, "OTHER") for y in y_true]
    cap_pred = [CAPABILITY_MAP.get(y, "OTHER") for y in y_pred]
    errors = Counter((t, p) for t, p in zip(y_true, y_pred) if t != p).most_common(8)
    return {
        "n": len(y_true),
        "accuracy": float(accuracy_score(y_true, y_pred)),
        "macro_f1": macro_f1(y_true, y_pred),
        "capability_routing_accuracy": float(accuracy_score(cap_true, cap_pred)),
        "top_confusions": [{"true": t, "pred": p, "count": c} for (t, p), c in errors],
    }


def run_tfidf(save_model: bool = True) -> dict[str, Any]:
    x_tr, y_tr, x_te, y_te = load_banking77()
    start = time.time()
    pipe = build_tfidf_logreg().fit(x_tr, y_tr)
    train_s = time.time() - start
    start = time.time()
    pred = pipe.predict(x_te).tolist()
    infer_ms = 1000 * (time.time() - start) / len(x_te)
    if save_model:
        MODELS.mkdir(exist_ok=True)
        with MODEL_PATH.open("wb") as f:
            pickle.dump({"pipeline": pipe}, f)
    res = score(y_te, pred)
    res.update(classifier="tfidf-logreg", train_seconds=round(train_s, 1), ms_per_query=round(infer_ms, 3))
    return res


def run_claude(limit: Optional[int] = None) -> dict[str, Any]:
    """Zero-shot Claude: the model picks one label from the 77 for each query."""
    import random

    import anthropic

    from banking_agent.config import AgentConfig, BudgetTracker

    _, _, x_te, y_te = load_banking77()
    labels = sorted(set(y_te))
    idx = list(range(len(x_te)))
    if limit:
        random.Random(0).shuffle(idx)
        idx = sorted(idx[:limit])
    client = anthropic.Anthropic()
    cfg = AgentConfig.load()
    model = cfg.claude.model
    budget = BudgetTracker.from_config(cfg, model_id=model)
    system = ("Classify the banking customer query into exactly one intent label from this list. "
              "Reply with the label only.\nLabels:\n" + "\n".join(labels))
    preds, trues = [], []
    for i in idx:
        budget.check_before_call()
        resp = client.messages.create(
            model=model, max_tokens=64, system=system, output_config={"effort": "low"},
            messages=[{"role": "user", "content": x_te[i]}],
        )
        budget.record(
            getattr(resp.usage, "input_tokens", 0) or 0,
            getattr(resp.usage, "output_tokens", 0) or 0,
        )
        text = "".join(b.text for b in resp.content if b.type == "text").strip().strip("`'\" .")
        preds.append(text if text in labels else "UNPARSEABLE")
        trues.append(y_te[i])
    res = score(trues, preds)
    res.update(classifier=f"claude-zero-shot ({model})", sampled=bool(limit), budget=budget.summary())
    return res


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--llm", action="store_true", help="also run zero-shot Claude (needs API key)")
    ap.add_argument("--limit", type=int, default=None, help="sample size for the LLM run")
    args = ap.parse_args(argv)

    results = {"dataset": "BANKING77 (PolyAI, official test split)", "runs": [run_tfidf()]}
    if args.llm:
        results["runs"].append(run_claude(args.limit))
    for r in results["runs"]:
        print(f"{r['classifier']:<32} n={r['n']:<5} accuracy={pct(r['accuracy'])}  macro-F1={pct(r['macro_f1'])}  "
              f"routing={pct(r['capability_routing_accuracy'])}")
    print("report:", save_report("banking77", results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
