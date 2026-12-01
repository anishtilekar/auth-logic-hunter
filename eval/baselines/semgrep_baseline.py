"""Baseline 3: Semgrep's community rulesets over each target's service sources.

Runs the official semgrep/semgrep Docker image (native Windows support is
unreliable) with `p/default` and `p/owasp-top-ten`, and saves the raw JSON.
Scoring happens in score.py.

Usage: python eval/baselines/semgrep_baseline.py [target ...]
"""

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "eval" / "results" / "raw"
CONFIGS = ["p/default", "p/owasp-top-ten"]


def run(target: str) -> Path:
    RAW.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    cmd = [
        "docker", "run", "--rm",
        "-v", f"{ROOT / 'targets'}:/src:ro",
        "semgrep/semgrep:latest",
        "semgrep", "scan", "--json", "--metrics=off", "--quiet", "--timeout=60",
        *[arg for cfg in CONFIGS for arg in ("--config", cfg)],
        f"/src/{target}/services",
    ]  # fmt: skip
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", check=False)
    if not proc.stdout.strip():
        raise SystemExit(f"semgrep produced no output for {target}: {proc.stderr[-2000:]}")
    data = json.loads(proc.stdout)
    data["_meta"] = {
        "tool": "semgrep",
        "target": target,
        "configs": CONFIGS,
        "seconds": round(time.monotonic() - started, 1),
        "version": data.get("version"),
    }
    out = RAW / f"semgrep-{target}.json"
    out.write_text(json.dumps(data, indent=1), encoding="utf-8")
    print(
        f"{target}: {len(data.get('results', []))} results in {data['_meta']['seconds']}s -> {out}"
    )
    return out


if __name__ == "__main__":
    for name in sys.argv[1:] or ["crapi", "seeded-race"]:
        run(name)
