"""Evaluation-wide LLM spend limit (default ₹100 across ALL evaluation runs).

Every paid run appends its real cost to results/spend.json. Before each run the
scripts ask for an allowance: the smaller of the per-run cap and what is left of
the evaluation budget. When nothing is left they stop instead of starting a run.

Only runs made through run_ours.py and llm_only.py are counted; archived
dashboard imports cost nothing and are not.
"""

import json
import os
import sys
from pathlib import Path

# Every evaluation script imports this module and prints rupee amounts; the
# Windows console defaults to cp1252, which cannot encode the rupee sign.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

LEDGER = Path(__file__).resolve().parent / "results" / "spend.json"
LIMIT_INR = float(os.environ.get("EVAL_BUDGET_INR", "100"))
PER_RUN_INR = float(os.environ.get("LLM_BUDGET_INR", "50"))
MIN_USEFUL_INR = 2.0  # below this a run can't finish a first round; don't start it


def _load() -> dict:
    if LEDGER.exists():
        return json.loads(LEDGER.read_text(encoding="utf-8"))
    return {"limit_inr": LIMIT_INR, "runs": []}


def spent() -> float:
    return round(sum(r["cost_inr"] for r in _load()["runs"]), 4)


def allowance() -> float:
    """Budget the next run may use, or raise if the evaluation budget is used up."""
    left = LIMIT_INR - spent()
    if left < MIN_USEFUL_INR:
        raise SystemExit(
            f"Evaluation budget used up: ₹{spent():.2f} of ₹{LIMIT_INR:.0f} spent "
            f"(₹{max(left, 0):.2f} left). Raise EVAL_BUDGET_INR to continue."
        )
    return round(min(PER_RUN_INR, left), 2)


def record(label: str, cost_inr: float, *, ok: bool = True) -> None:
    ledger = _load()
    ledger["limit_inr"] = LIMIT_INR
    ledger["runs"].append({"run": label, "cost_inr": round(cost_inr, 4), "ok": ok})
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    LEDGER.write_text(json.dumps(ledger, indent=2), encoding="utf-8")
    print(f"evaluation spend: ₹{spent():.2f} of ₹{LIMIT_INR:.0f}")
