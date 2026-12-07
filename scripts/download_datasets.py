"""
Download the public benchmark datasets used to evaluate the agent.

Usage:
    python scripts/download_datasets.py            # all datasets that need no login
    python scripts/download_datasets.py banking77  # just one

Datasets (saved under datasets/external/, which is git-ignored):
- banking77   PolyAI BANKING77 intent dataset (13,083 queries, 77 intents), CC-BY-4.0
- clinc150    CLINC150 "plus" config with out-of-scope queries, CC-BY-3.0

BANKING77 and CLINC150 come from the official HuggingFace mirrors (PolyAI/banking77,
clinc/clinc_oos) and are saved as CSV files with `text,label` columns.
- creditcard  ULB Credit Card Fraud (284,807 card transactions), via OpenML id 1597, DbCL
- paysim      PaySim mobile-money fraud simulation (Kaggle; needs a Kaggle login, see below)

PaySim needs a Kaggle account. Either put the CSV at
datasets/external/paysim/paysim.csv yourself, or install the Kaggle CLI with
credentials in ~/.kaggle/kaggle.json and run this script with `paysim`.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXTERNAL = ROOT / "datasets" / "external"

HF_PARQUET = "https://huggingface.co/api/datasets/{repo}/parquet/{config}/{split}/0.parquet"
HF_INFO = "https://datasets-server.huggingface.co/info?dataset={repo}&config={config}"
CREDITCARD_OPENML_ID = 1597


def _fetch(url: str, dest: Path) -> None:
    if dest.exists() and dest.stat().st_size > 0:
        print(f"  exists: {dest.relative_to(ROOT)}")
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"  downloading {url}")
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(url, timeout=120) as resp, tmp.open("wb") as f:
        shutil.copyfileobj(resp, f)
    tmp.replace(dest)
    print(f"  saved: {dest.relative_to(ROOT)} ({dest.stat().st_size:,} bytes)")


def _hf_to_csv(repo: str, config: str, splits: tuple[str, ...], label_field: str, out_dir: Path) -> None:
    """Fetch a HuggingFace parquet export and save each split as text,label CSV."""
    import json

    import pandas as pd

    if all((out_dir / f"{s}.csv").exists() for s in splits):
        print(f"  exists: {out_dir.relative_to(ROOT)}")
        return
    with urllib.request.urlopen(HF_INFO.format(repo=repo, config=config), timeout=60) as resp:
        info = json.load(resp)
    names = info["dataset_info"]["features"][label_field]["names"]
    out_dir.mkdir(parents=True, exist_ok=True)
    for split in splits:
        raw = out_dir / f"{split}.parquet"
        _fetch(HF_PARQUET.format(repo=repo, config=config, split=split), raw)
        frame = pd.read_parquet(raw)
        frame = pd.DataFrame({"text": frame["text"], "label": [names[i] for i in frame[label_field]]})
        frame.to_csv(out_dir / f"{split}.csv", index=False)
        raw.unlink()
        print(f"  saved: {(out_dir / f'{split}.csv').relative_to(ROOT)} ({len(frame):,} rows)")


def download_banking77() -> None:
    print("[banking77]")
    _hf_to_csv("PolyAI/banking77", "default", ("train", "test"), "label", EXTERNAL / "banking77")


def download_clinc150() -> None:
    print("[clinc150]")
    _hf_to_csv("clinc/clinc_oos", "plus", ("train", "validation", "test"), "intent", EXTERNAL / "clinc150")


def download_creditcard() -> None:
    print("[creditcard]")
    dest = EXTERNAL / "creditcard" / "creditcard.csv"
    if dest.exists():
        print(f"  exists: {dest.relative_to(ROOT)}")
        return
    from sklearn.datasets import fetch_openml

    print(f"  fetching OpenML dataset {CREDITCARD_OPENML_ID} (about 150 MB, may take a few minutes)")
    frame = fetch_openml(data_id=CREDITCARD_OPENML_ID, as_frame=True, parser="auto").frame
    dest.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(dest, index=False)
    print(f"  saved: {dest.relative_to(ROOT)} ({len(frame):,} rows)")


def download_paysim() -> None:
    print("[paysim]")
    dest_dir = EXTERNAL / "paysim"
    if (dest_dir / "paysim.csv").exists():
        print("  exists: datasets/external/paysim/paysim.csv")
        return
    if shutil.which("kaggle") is None:
        print("  skipped: Kaggle CLI not installed. Download 'ealaxi/paysim1' from Kaggle and save it as")
        print("           datasets/external/paysim/paysim.csv")
        return
    dest_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["kaggle", "datasets", "download", "-d", "ealaxi/paysim1", "-p", str(dest_dir), "--unzip"],
        check=True,
    )
    csvs = sorted(dest_dir.glob("*.csv"))
    if csvs:
        csvs[0].rename(dest_dir / "paysim.csv")
        print("  saved: datasets/external/paysim/paysim.csv")


DOWNLOADERS = {
    "banking77": download_banking77,
    "clinc150": download_clinc150,
    "creditcard": download_creditcard,
    "paysim": download_paysim,
}
DEFAULT = ["banking77", "clinc150", "creditcard"]


def main(argv: list[str]) -> int:
    names = argv or DEFAULT
    for name in names:
        if name not in DOWNLOADERS:
            print(f"Unknown dataset '{name}'. Choose from: {', '.join(DOWNLOADERS)}")
            return 2
        try:
            DOWNLOADERS[name]()
        except Exception as exc:  # keep going so one failed source doesn't block the rest
            print(f"  FAILED: {exc}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
