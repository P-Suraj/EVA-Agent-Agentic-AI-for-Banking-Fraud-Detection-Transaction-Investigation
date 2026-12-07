"""Shared paths and metric helpers for the benchmark suite."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
EXTERNAL = ROOT / "datasets" / "external"
MODELS = ROOT / "models"
REPORTS = ROOT / "reports"


class DatasetMissing(RuntimeError):
    pass


def require(path: Path, hint: str) -> Path:
    if not path.exists():
        try:
            display = str(path.relative_to(ROOT))
        except ValueError:
            display = str(path)
        raise DatasetMissing(f"{display} not found. {hint}")
    return path


def save_report(name: str, payload: dict[str, Any]) -> Path:
    REPORTS.mkdir(exist_ok=True)
    out = REPORTS / f"{name}.json"
    out.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")
    return out


def pct(x: float) -> str:
    return f"{100 * x:.2f}%"
