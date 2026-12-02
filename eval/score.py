"""Score every raw result under results/raw and write results.json,
results.csv, RESULTS.md and results/recall_precision.png.

Reads only saved JSON, so re-scoring never calls an LLM again.

Usage: uv run --project backend --with matplotlib python eval/score.py
"""

import csv
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
import scoring

EVAL = Path(__file__).resolve().parent
RAW = EVAL / "results" / "raw"
TOOLS = {
    "ours": "Auth-Logic Hunter (LLM + Z3 + replay)",
    "ours-archived": "Auth-Logic Hunter, archived free-tier runs",
    "llm": "LLM only (same model, no solver)",
    "semgrep": "Semgrep (p/default + p/owasp-top-ten)",
}


def _mean(xs: list[float]) -> float | None:
    return round(statistics.fmean(xs), 3) if xs else None


def _std(xs: list[float]) -> float | None:
    return round(statistics.pstdev(xs), 3) if len(xs) > 1 else (0.0 if xs else None)


def collect() -> dict[str, dict[str, list[dict[str, Any]]]]:
    gt = scoring.load_ground_truth()
    rows: dict[str, dict[str, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for path in sorted(RAW.glob("*.json")):
        if "-fixed-" in path.stem:
            continue  # fixed builds have no bugs to recall; see _fixed_section
        data = json.loads(path.read_text(encoding="utf-8"))
        tool = path.stem.split("-", 1)[0]
        # Archived dashboard runs used a different (withdrawn) model; keep them
        # out of the prod rows so the two are never averaged together.
        if tool == "ours" and "-db" in path.stem:
            tool = "ours-archived"
        if tool == "semgrep":
            target = data["_meta"]["target"]
            s = scoring.score_semgrep(data.get("results", []), gt[target])
            s |= {
                "cost_inr": 0.0,
                "seconds": data["_meta"]["seconds"],
                "file": path.name,
            }
        else:
            target = data["target_name"] if tool.startswith("ours") else data["target"]
            claims = (
                scoring.claims_from_ours(data)
                if tool.startswith("ours")
                else scoring.claims_from_llm_only(data)
            )
            s = scoring.score_claims(claims, gt[target]).as_dict()
            cost = (
                data["summary"]["llm_cost_inr"] if tool.startswith("ours") else data["llm_cost_inr"]
            )
            s |= {
                "cost_inr": cost,
                "seconds": data.get("seconds"),
                "llm_env": data.get("llm_env"),
                "source": data.get("source") or "fresh scan",
                "replay": data.get("replay_enabled", tool.startswith("ours")),
                "file": path.name,
            }
        rows[tool][target].append(s)
    return rows


def aggregate(rows: dict[str, dict[str, list[dict[str, Any]]]]) -> list[dict[str, Any]]:
    gt = scoring.load_ground_truth()
    out = []
    for tool in TOOLS:
        for target, runs in sorted(rows.get(tool, {}).items()):
            precisions = [r["precision"] for r in runs if r["precision"] is not None]
            found_sets = [set(r["found"]) for r in runs]
            out.append(
                {
                    "tool": tool,
                    "target": target,
                    "runs": len(runs),
                    "in_scope": len(gt[target]["in_scope"]),
                    "recall_mean": _mean([r["recall"] for r in runs]),
                    "recall_std": _std([r["recall"] for r in runs]),
                    "precision_mean": _mean(precisions),
                    "precision_std": _std(precisions),
                    "claims_mean": _mean([r["claims"] for r in runs]),
                    "fp_mean": _mean([r["fp"] for r in runs]),
                    "novel_confirmed_mean": _mean([r["novel_confirmed"] for r in runs]),
                    "found_any": sorted(set().union(*found_sets)),
                    "found_every": sorted(set.intersection(*found_sets)) if found_sets else [],
                    "confirmed_any": sorted({b for r in runs for b in r["confirmed_found"]}),
                    "cost_inr_mean": _mean([r["cost_inr"] or 0.0 for r in runs]),
                    "seconds_mean": _mean([r["seconds"] or 0.0 for r in runs]),
                    "llm_env": next((r.get("llm_env") for r in runs if r.get("llm_env")), None),
                }
            )
    return out


def _pct(x: float | None, sd: float | None = None) -> str:
    if x is None:
        return "n/a"
    return f"{x * 100:.0f}%" + (f" ± {sd * 100:.0f}" if sd else "")


def _fixed_section() -> list[str]:
    """LLM end-to-end runs against the fixed builds. Every reported finding here
    is a false positive by construction, so the count is the metric."""
    files = sorted(RAW.glob("*-fixed-*.json"))
    if not files:
        return []
    out = [
        "",
        "## Fixed builds, LLM end to end",
        "",
        "The fixed builds contain none of the planted bugs, so any reported finding is a "
        "false positive. The LLM-only baseline never contacts the app: its fixed-build run "
        "sees exactly the same input as its vulnerable-build run.",
        "",
        "| Tool | Target | Round | Reported findings | Confirmed live | Unverified |",
        "|---|---|---|---|---|---|",
    ]
    for path in sorted(files, key=lambda p: (p.stem.split("-", 1)[0], p.stem)):
        data = json.loads(path.read_text(encoding="utf-8"))
        tool = path.stem.split("-", 1)[0]
        target, rnd = path.stem.rsplit("-fixed-", 1)
        target = target.split("-", 1)[1]
        if tool == "ours":
            reported = [f for f in data["findings"] if f.get("severity") in scoring.REPORTED]
            confirmed = sum((f.get("replay") or {}).get("outcome") == "confirmed" for f in reported)
            out.append(
                f"| {TOOLS['ours']} | {target} | {rnd} | {len(reported)} | {confirmed} | "
                f"{len(reported) - confirmed} |"
            )
        else:
            n = len(data.get("vulnerabilities") or [])
            out.append(f"| {TOOLS['llm']} | {target} | {rnd} | {n} | 0 | {n} |")
    return out


def _paired_section() -> list[str]:
    """Vulnerable/fixed pair results (no LLM), if they have been run."""
    out: list[str] = []
    sources = [
        ("seeded-authz (our planted bugs, own build)", "paired.json"),
        ("VAmPI (third-party app, its own vulnerable/fixed switch)", "paired-vampi.json"),
    ]
    for title, name in sources:
        path = EVAL / "results" / name
        if not path.exists():
            continue
        rows = json.loads(path.read_text(encoding="utf-8"))
        cases = list(dict.fromkeys(r["case"] for r in rows))
        by = {(r["case"], r["build"]): r for r in rows}

        def cell(r: dict[str, Any] | None) -> str:
            if r is None:
                return "n/a"
            return f"{r['z3']} / {r['replay'] or '-'}" + (" **reported**" if r["reported"] else "")

        out += [
            "",
            f"## Paired run, no LLM: {title}",
            "",
            "Same hand-written chains through Z3 then live replay, against both builds.",
            "",
            "| Case | Class | Vulnerable build (Z3 / replay) | Fixed build (Z3 / replay) |",
            "|---|---|---|---|",
        ]
        for c in cases:
            v, f = by.get((c, "vulnerable")), by.get((c, "fixed"))
            out.append(f"| {c} | {(v or f)['kind']} | {cell(v)} | {cell(f)} |")
        reported_fixed = sum(r["reported"] for r in rows if r["build"] == "fixed")
        out += ["", f"Findings reported on the fixed build: **{reported_fixed}**."]
    return out


def write_markdown(agg: list[dict[str, Any]], rows: dict[str, Any]) -> None:
    gt = scoring.load_ground_truth()
    neo_note = EVAL / "results" / "neo.md"
    lines = [
        "# Evaluation results",
        "",
        (
            "Generated by `eval/score.py` from the raw outputs in `eval/results/raw/`. "
            "Ground truth and scoring rules: `eval/ground_truth.json`, `eval/scoring.py`."
        ),
        "",
        "## Summary",
        "",
        "| Tool | Target | Runs | Recall | Precision | Claims | False pos. "
        "| Confirmed live | ₹/run | s/run |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for a in agg:
        lines.append(
            f"| {TOOLS[a['tool']]} | {a['target']} | {a['runs']} | "
            f"{_pct(a['recall_mean'], a['recall_std'])} | "
            f"{_pct(a['precision_mean'], a['precision_std'])} | {a['claims_mean']:.1f} | "
            f"{a['fp_mean']:.1f} | {len(a['confirmed_any'])} | "
            f"{a['cost_inr_mean']:.2f} | {a['seconds_mean']:.0f} |"
        )
    if "llm" not in rows:
        lines += [
            "",
            "The LLM-only baseline has no rows: it needs a paid LLM key (both free tiers "
            "were withdrawn in September 2026) and was not run. Its script is "
            "`eval/baselines/llm_only.py`.",
        ]
    lines += ["", "## Provenance of each run", ""]
    lines += ["| File | Tool | Target | Source | LLM | Replay |", "|---|---|---|---|---|---|"]
    for tool, by_target in rows.items():
        for target, runs in sorted(by_target.items()):
            for r in runs:
                lines.append(
                    f"| `{r['file']}` | {tool} | {target} | {r.get('source', 'fresh scan')} | "
                    f"{r.get('llm_env') or 'none'} | "
                    f"{'on' if r.get('replay') else 'off' if tool != 'semgrep' else 'n/a'} |"
                )
    lines += _fixed_section()
    lines += _paired_section()
    lines += ["", "## Ground-truth bugs found", ""]
    header = "| Bug | Multi-step | " + " | ".join(TOOLS[t].split(" (")[0] for t in TOOLS) + " |"
    lines += [header, "|---|---|" + "---|" * len(TOOLS)]
    by_key = {(a["tool"], a["target"]): a for a in agg}
    for target, spec in gt.items():
        for bug in spec["in_scope"]:
            cells = []
            for tool in TOOLS:
                a = by_key.get((tool, target))
                if a is None:
                    cells.append("not run")
                elif bug["id"] in a["confirmed_any"]:
                    cells.append("proven + replayed")
                elif bug["id"] in a["found_every"]:
                    cells.append(f"found ({a['runs']}/{a['runs']} runs)")
                elif bug["id"] in a["found_any"]:
                    n = sum(bug["id"] in r["found"] for r in rows[tool][target])
                    cells.append(f"found ({n}/{a['runs']} runs)")
                else:
                    cells.append("missed")
            kind = "race" if bug.get("race") else ("yes" if bug.get("multi_step") else "no")
            lines.append(
                f"| `{bug['id']}` {bug['challenge']} | {kind} | " + " | ".join(cells) + " |"
            )
    lines += [
        "",
        "## How to read this",
        "",
        (
            "- **Recall**: share of in-scope ground-truth bugs the tool reported "
            "(mean ± std over repeats)."
        ),
        (
            "- **Precision**: (true positives + live-confirmed findings outside the "
            "ground truth) / "
            "distinct claims. A claim is one (endpoint, bug class) pair."
        ),
        (
            "- **Confirmed live**: ground-truth bugs whose proof was also replayed successfully "
            "against the running application."
        ),
        (
            "- Semgrep is scored by location: an access-control-class result (CWE-284/285/639/"
            "862/863/915/362/367) inside the vulnerable handler counts as finding that bug. "
            "Its results in other classes (injection, crypto, config) target different bugs and "
            "are counted separately: "
            + ", ".join(
                f"{a['target']}: "
                f"{sum(r.get('other_class_results', 0) for r in rows['semgrep'][a['target']])}"
                for a in agg
                if a["tool"] == "semgrep"
            )
            + "."
        ),
        (
            "- Out-of-scope crAPI challenges (injection, data exposure, JWT, rate limiting) are "
            "listed with reasons in `eval/ground_truth.json`; no tool is scored on them."
        ),
        "",
    ]
    if neo_note.exists():
        lines += ["## NEO", "", neo_note.read_text(encoding="utf-8").strip(), ""]
    lines += [
        "## Reproducing with a paid model",
        "",
        "With `TOGETHER_API_KEY` in `.env` and both targets running (crAPI on :8888, "
        "seeded-race on :8090), each run is capped at ₹50 and the whole evaluation at "
        "₹100 (`EVAL_BUDGET_INR`, tracked in `eval/results/spend.json`; the scripts stop "
        "when it is used up). That fits about 5 to 10 runs, so start with one repeat "
        "per tool and target (`--repeats 1`):",
        "",
        "```powershell",
        "cd backend",
        "$env:LLM_ENV = 'prod'",
        "python -m uv run python ../eval/run_ours.py seeded-race --repeats 1",
        "python -m uv run python ../eval/run_ours.py crapi --repeats 1",
        "python -m uv run python ../eval/baselines/llm_only.py seeded-race --repeats 1",
        "python -m uv run python ../eval/baselines/llm_only.py crapi --repeats 1",
        "cd ..",
        "python -m uv run --project backend --with matplotlib python eval/score.py",
        "```",
        "",
    ]
    (EVAL / "RESULTS.md").write_text("\n".join(lines), encoding="utf-8")


def write_chart(agg: list[dict[str, Any]]) -> None:
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        print("matplotlib not installed; skipping chart")
        return
    targets = sorted({a["target"] for a in agg})
    fig, axes = plt.subplots(1, len(targets), figsize=(5.2 * len(targets), 3.4), squeeze=False)
    colors = {
        "ours": "#1f2433",
        "ours-archived": "#5b6b85",
        "llm": "#c0763b",
        "semgrep": "#8a93a6",
    }
    for ax, target in zip(axes[0], targets, strict=True):
        rows = [a for a in agg if a["target"] == target]
        x = range(len(rows))
        width = 0.38
        ax.bar(
            [i - width / 2 for i in x],
            [a["recall_mean"] or 0 for a in rows],
            width,
            color=[colors[a["tool"]] for a in rows],
            label="recall",
        )
        ax.bar(
            [i + width / 2 for i in x],
            [a["precision_mean"] or 0 for a in rows],
            width,
            color=[colors[a["tool"]] for a in rows],
            alpha=0.45,
            hatch="//",
            label="precision",
        )
        ax.set_xticks(list(x), [TOOLS[a["tool"]].split(" (")[0] for a in rows], fontsize=8)
        ax.set_ylim(0, 1.05)
        ax.set_title(target, fontsize=10)
        ax.spines[["top", "right"]].set_visible(False)
        ax.yaxis.set_major_formatter(lambda v, _p: f"{v:.0%}")
    axes[0][0].legend(["recall (solid)", "precision (hatched)"], fontsize=8, frameon=False)
    fig.tight_layout()
    fig.savefig(EVAL / "results" / "recall_precision.png", dpi=180)


def main() -> None:
    rows = collect()
    agg = aggregate(rows)
    out = EVAL / "results"
    out.mkdir(exist_ok=True)
    (out / "results.json").write_text(
        json.dumps({"aggregate": agg, "runs": rows}, indent=2), encoding="utf-8"
    )
    with (out / "results.csv").open("w", newline="", encoding="utf-8") as fh:
        fields = [k for k in agg[0] if not isinstance(agg[0][k], list)] if agg else []
        writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(agg)
    write_markdown(agg, rows)
    write_chart(agg)
    for a in agg:
        print(
            f"{a['tool']:8} {a['target']:12} recall={_pct(a['recall_mean'])} "
            f"precision={_pct(a['precision_mean'])} found={a['found_any']}"
        )


if __name__ == "__main__":
    main()
