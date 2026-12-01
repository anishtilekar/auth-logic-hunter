"""`authhunter`: the pipeline without the dashboard or a database.

`scan` runs exactly what the API runs (pipeline/orchestrator.py), prints
progress and a findings table, writes HTML / Markdown / JSON reports, and exits
non-zero when a finding at or above --fail-on is found, so CI can gate on it.
"""

import asyncio
import json
import sys
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

import typer

from app.api.report import render_markdown, render_report
from app.core.config import settings
from app.core.paths import resolve_target
from app.pipeline.cost import CostMeter, estimate_tokens
from app.pipeline.orchestrator import PipelineHooks, PipelineResult, run_pipeline
from app.pipeline.severity import sort_key, with_severity
from app.pipeline.stage1_state_model.builder import build_application_model
from app.pipeline.stage2_invariants.prompt import SYSTEM_PROMPT, build_user_prompt

app = typer.Typer(help="Find multi-step and race-condition authorization bugs, proven with Z3.")


@app.callback()
def _use_utf8_output() -> None:
    """The Windows console defaults to cp1252, which cannot print the rupee sign
    used in cost lines; without this a scan crashes while printing its summary."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")


EXIT_FINDINGS = 1
EXIT_ERROR = 2


class FailOn(StrEnum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    NONE = "none"


class LlmEnv(StrEnum):
    DEV = "dev"
    NVIDIA = "nvidia"
    PROD = "prod"


@app.command()
def version() -> None:
    """Print the CLI version."""
    typer.echo("auth-logic-hunter 1.0.0")


@app.command(name="build-model")
def build_model(
    target: Path = typer.Option(..., help="Target app root (e.g. targets/crapi)"),
    out: Path = typer.Option(Path("application-model.json"), help="Output JSON path"),
) -> None:
    """Run Stage 1: build the Application Model from a target's OpenAPI spec + source."""
    model = build_application_model(target)
    out.write_text(model.model_dump_json(indent=2), encoding="utf-8")
    typer.echo(
        f"Wrote {out} — {len(model.resources)} resources, "
        f"{len(model.endpoints)} endpoints, {len(model.transitions)} transitions"
    )


# Output is the uncertain half of the bill: a reasoning model may think for many
# tokens before answering. These bracket what we've seen, not a guarantee.
_OUT_TOKENS_LOW = 8_000
_OUT_TOKENS_HIGH = 40_000
_LLM_CALLS = 3  # invariants, hypotheses, one refinement round


def _dry_run(target_dir: Path, name: str, budget_inr: float | None) -> None:
    """Build the model and price the scan without calling the LLM."""
    model = build_application_model(target_dir)
    stage2 = build_user_prompt(model)
    prompt_tokens = estimate_tokens(SYSTEM_PROMPT, stage2)
    # Stage 3 re-sends the model plus the invariants (~10, a few hundred chars
    # each); the refinement round adds the refuted chains on top of that.
    stage3 = prompt_tokens + estimate_tokens("x" * 3_000)
    total_in = prompt_tokens + stage3 * (_LLM_CALLS - 1)
    meter = CostMeter.from_settings(budget_inr)
    low = meter.inr_for(total_in, _OUT_TOKENS_LOW)
    high = meter.inr_for(total_in, _OUT_TOKENS_HIGH)
    typer.echo(
        f"{name}: {len(model.resources)} resources, {len(model.endpoints)} endpoints\n"
        f"  first prompt  ~{prompt_tokens:,} tokens\n"
        f"  whole scan    ~{total_in:,} input tokens over {_LLM_CALLS} calls\n"
        f"  estimated cost  ₹{low:.2f} to ₹{high:.2f} on '{settings.llm_env}' "
        f"(cap ₹{meter.budget_inr:.0f})"
    )
    if low > meter.budget_inr:
        typer.secho("  likely to hit the cap before finishing", fg=typer.colors.YELLOW)


class _ConsoleHooks(PipelineHooks):
    _LABELS = {
        "invariants": "Stage 2  extracting invariants (LLM)",
        "hypotheses": "Stage 3  generating attack hypotheses (LLM)",
        "solving": "Stage 4-5  encoding + proving with Z3",
        "replaying": "Stage 6  replaying proven chains against the live app",
        "refining": "Stage 3  refining from refuted chains (LLM)",
        "budget_reached": "budget  spend cap reached, stopping refinement",
        "replay_auth_failed": "replay  login failed, replaying unauthenticated",
    }

    def __init__(self, quiet: bool) -> None:
        self.quiet = quiet

    async def on_stage(self, stage: str, **extra: Any) -> None:
        if self.quiet:
            return
        label = self._LABELS.get(stage, stage)
        suffix = f" (round {extra['round']})" if "round" in extra else ""
        typer.secho(f"  > {label}{suffix}", fg=typer.colors.BRIGHT_BLACK, err=True)


def _resolve(target: str) -> tuple[Path, str]:
    """A bare name means targets/<name>; anything else is a path to an app root."""
    as_path = Path(target)
    if as_path.is_dir() and (as_path / "openapi-spec").is_dir():
        return as_path.resolve(), as_path.resolve().name
    return resolve_target(target), target


def _run_dict(name: str, outcome: PipelineResult, started: datetime) -> dict[str, Any]:
    """Same shape as the API's RunDetail, so both report renderers work unchanged."""
    cost = outcome.meter.as_dict()
    return {
        "id": "cli",
        "target_name": name,
        "status": "completed",
        "created_at": started.isoformat(),
        "completed_at": datetime.now(UTC).isoformat(),
        "llm_env": settings.llm_env,
        "llm_cost_inr": cost["llm_cost_inr"],
        "prompt_tokens": cost["prompt_tokens"],
        "completion_tokens": cost["completion_tokens"],
        "budget_reached": outcome.budget_reached,
        "summary": outcome.summary(),
        "application_model": outcome.model.model_dump(mode="json"),
        "invariants": [i.model_dump(mode="json") for i in outcome.invariants],
        "hypotheses": [h.model_dump(mode="json") for h in outcome.hypotheses],
        "findings": [with_severity(r.model_dump(mode="json")) for r in outcome.results],
    }


def _print_table(run: dict[str, Any]) -> None:
    findings = sorted(run["findings"], key=lambda f: sort_key(f["severity"]))
    colors = {
        "critical": typer.colors.RED,
        "high": typer.colors.BRIGHT_RED,
        "medium": typer.colors.YELLOW,
    }
    typer.echo("")
    for f in findings:
        outcome = (f.get("replay") or {}).get("outcome", "-")
        typer.secho(f"  {f['severity'].upper():<9}", fg=colors.get(f["severity"]), nl=False)
        typer.echo(
            f"z3={f['verdict']:<11} replay={outcome:<12} {f.get('invariant_statement') or ''}"
        )
    s = run["summary"]
    typer.echo(
        f"\n{s['findings']} findings ({s['proven']} proven, {s['confirmed']} replay-confirmed) "
        f"from {s['hypotheses']} hypotheses and {s['invariants']} invariants. "
        f"LLM: {settings.llm_env}, {s['llm_calls']} calls, "
        f"{s['prompt_tokens'] + s['completion_tokens']} tokens, ₹{s['llm_cost_inr']:.2f}"
        + (" (budget reached)" if s["budget_reached"] else "")
    )


@app.command()
def scan(
    target: str = typer.Option(..., help="Target name under targets/ or a path to an app root"),
    replay: bool = typer.Option(False, help="Replay proven chains against the running app"),
    base_url: str | None = typer.Option(None, help="Override the target's replay base URL"),
    llm_env: LlmEnv | None = typer.Option(None, help="LLM tier; defaults to LLM_ENV"),
    rounds: int | None = typer.Option(None, min=1, help="Max hypothesis rounds"),
    budget_inr: float | None = typer.Option(None, min=0, help="Per-run LLM spend cap in ₹"),
    html: Path | None = typer.Option(None, help="Write the HTML report here"),
    md: Path | None = typer.Option(None, help="Write the Markdown summary here"),
    json_out: Path | None = typer.Option(None, "--json", help="Write the full results JSON here"),
    fail_on: FailOn = typer.Option(FailOn.HIGH, help="Exit 1 if a finding is at least this severe"),
    quiet: bool = typer.Option(False, "--quiet", "-q", help="No progress output"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Estimate the LLM cost; no LLM calls"),
) -> None:
    """Run the full pipeline headlessly against one target."""
    if llm_env is not None:
        settings.llm_env = llm_env.value
    if budget_inr is not None:
        settings.llm_budget_inr = budget_inr

    try:
        target_dir, name = _resolve(target)
    except (FileNotFoundError, ValueError) as exc:
        typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(EXIT_ERROR) from exc

    if dry_run:
        _dry_run(target_dir, name, budget_inr)
        return

    started = datetime.now(UTC)
    if not quiet:
        typer.echo(f"Scanning {name} ({target_dir}) with LLM tier '{settings.llm_env}'", err=True)
    try:
        outcome = asyncio.run(
            run_pipeline(
                target_dir,
                name,
                replay_enabled=replay,
                base_url=base_url,
                rounds=rounds,
                hooks=_ConsoleHooks(quiet),
            )
        )
    except Exception as exc:  # noqa: BLE001 — reported as a CLI error with a distinct exit code
        typer.secho(f"error: scan failed: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(EXIT_ERROR) from exc

    run = _run_dict(name, outcome, started)
    if html:
        html.write_text(render_report(run), encoding="utf-8")
    if md:
        md.write_text(render_markdown(run), encoding="utf-8")
    if json_out:
        json_out.write_text(json.dumps(run, indent=2), encoding="utf-8")
    if not quiet:
        _print_table(run)

    if fail_on != FailOn.NONE and any(
        sort_key(f["severity"]) <= sort_key(fail_on.value) for f in run["findings"]
    ):
        raise typer.Exit(EXIT_FINDINGS)


if __name__ == "__main__":
    app()
