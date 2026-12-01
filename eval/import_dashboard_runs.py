"""Import completed dashboard runs as evaluation evidence, at no LLM cost.

Used for the archived runs made on OpenRouter's free GLM 5.2 tier before that
tier was withdrawn. They are labelled as such (`llm_env`, `source`) so the
results never pass them off as runs of the planned prod model.

Usage: python eval/import_dashboard_runs.py <run id> [<run id> ...]
       (backend must be serving on http://localhost:8000)
"""

import json
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

RAW = Path(__file__).resolve().parent / "results" / "raw"
API = "http://localhost:8000"


def _seconds(run: dict) -> float | None:
    if not run.get("completed_at"):
        return None
    start = datetime.fromisoformat(run["created_at"])
    end = datetime.fromisoformat(run["completed_at"])
    return round((end - start).total_seconds(), 1)


def import_run(run_id: int) -> Path:
    with urllib.request.urlopen(f"{API}/runs/{run_id}") as resp:  # noqa: S310 — local API
        run = json.load(resp)
    if run["status"] != "completed":
        raise SystemExit(f"run {run_id} is {run['status']}, not completed")
    run |= {
        "tool": "ours",
        "repeat": f"db{run_id}",
        "source": f"dashboard run #{run_id} ({run['created_at'][:10]})",
        "llm_env": "dev (GLM 5.2 free tier, archived)",
        "seconds": _seconds(run),
        "summary": {"llm_cost_inr": run.get("llm_cost_inr") or 0.0},
    }
    RAW.mkdir(parents=True, exist_ok=True)
    out = RAW / f"ours-{run['target_name']}-db{run_id}.json"
    out.write_text(json.dumps(run, indent=2), encoding="utf-8")
    print(f"run #{run_id} ({run['target_name']}) -> {out.name}")
    return out


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        import_run(int(arg))
