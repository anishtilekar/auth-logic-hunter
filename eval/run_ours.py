"""Run Auth-Logic Hunter itself for the evaluation: `authhunter scan --json`,
N repeats per target, each saved to results/raw/ours-<target>-<n>.json.

Replay is on, so proven findings are checked against the live target (crAPI on
:8888 and seeded-race on :8090 must be running). Each run is capped by the
per-run budget like any other scan.

For a vulnerable/fixed pair, `--build fixed --base-url <url>` scans the same
target (same spec and source) but replays against the fixed build, and saves to
ours-<target>-fixed-<n>.json. Those runs are not scored for recall: the bugs are
absent by construction, so every reported finding there is a false positive.

Usage (from backend/): uv run python ../eval/run_ours.py <target> [--repeats N]
                       [--build fixed --base-url http://localhost:8092]
"""

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import budget

RAW = Path(__file__).resolve().parent / "results" / "raw"


def run_once(
    target: str, repeat: int, replay: bool, build: str = "vulnerable", base_url: str | None = None
) -> Path:
    allowed = budget.allowance()
    RAW.mkdir(parents=True, exist_ok=True)
    tag = f"{target}-fixed" if build == "fixed" else target
    out = RAW / f"ours-{tag}-{repeat}.json"
    cmd = [
        sys.executable, "-m", "app.cli.main", "scan",
        "--target", target, "--json", str(out), "--fail-on", "none", "--quiet",
        "--budget-inr", str(allowed),
    ]  # fmt: skip
    if replay:
        cmd.append("--replay")
    if base_url:
        cmd += ["--base-url", base_url]
    started = time.monotonic()
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", check=False)
    if proc.returncode != 0 or not out.exists():
        # Cost of a failed scan is unknown; the per-run cap bounds it.
        budget.record(f"ours-{tag}-{repeat} (failed)", 0.0, ok=False)
        raise SystemExit(f"scan failed for {target} #{repeat}:\n{proc.stderr[-3000:]}")
    data = json.loads(out.read_text(encoding="utf-8"))
    data["tool"] = "ours"
    data["repeat"] = repeat
    data["build"] = build
    data["replay_base_url"] = base_url
    data["seconds"] = round(time.monotonic() - started, 1)
    out.write_text(json.dumps(data, indent=2), encoding="utf-8")
    s = data["summary"]
    budget.record(f"ours-{tag}-{repeat}", s["llm_cost_inr"])
    print(
        f"ours {tag} #{repeat}: {s['findings']} findings, {s['proven']} proven, "
        f"{s['confirmed']} confirmed, ₹{s['llm_cost_inr']:.2f}, {data['seconds']}s"
    )
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("target")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--start", type=int, default=1)
    parser.add_argument("--no-replay", action="store_true")
    parser.add_argument("--build", choices=["vulnerable", "fixed"], default="vulnerable")
    parser.add_argument("--base-url", default=None)
    args = parser.parse_args()
    if args.build == "fixed" and not args.base_url:
        parser.error("--build fixed needs --base-url pointing at the fixed build")
    for n in range(args.start, args.start + args.repeats):
        run_once(args.target, n, not args.no_replay, args.build, args.base_url)
