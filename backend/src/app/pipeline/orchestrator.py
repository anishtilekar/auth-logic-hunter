"""The full six-stage pipeline as one plain async function.

The API (with a database and live events) and the CLI (with neither) both run
exactly this. Anything they do differently, such as persisting results or
printing progress, happens in `PipelineHooks`, so the stage order, the
counterexample loop and replay live in one place.
"""

import asyncio
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.core.config import settings
from app.pipeline.cost import BudgetExceeded, CostMeter, metered
from app.pipeline.stage1_state_model.builder import build_application_model
from app.pipeline.stage1_state_model.schema import ApplicationModel
from app.pipeline.stage2_invariants.extractor import extract_invariants
from app.pipeline.stage2_invariants.schema import SecurityInvariant
from app.pipeline.stage3_hypotheses.generator import generate_hypotheses
from app.pipeline.stage3_hypotheses.schema import Hypothesis
from app.pipeline.stage5_solver.schema import ProofResult, Verdict
from app.pipeline.stage5_solver.solver import match_invariant, prove_all, refutation_summary
from app.pipeline.stage6_replay.auth import authenticate
from app.pipeline.stage6_replay.replayer import replay
from app.pipeline.stage6_replay.schema import ReplayOutcome
from app.pipeline.stage6_replay.targets import ReplayTarget, target_for

logger = logging.getLogger(__name__)

REFUTED = {Verdict.UNSAT, Verdict.INVALID}


class PipelineHooks:
    """No-op base. Subclasses override only the events they care about."""

    async def on_stage(self, stage: str, **extra: Any) -> None:
        return None

    async def on_model(self, model: ApplicationModel) -> None:
        return None

    async def on_invariants(self, invariants: list[SecurityInvariant]) -> None:
        return None

    async def on_hypotheses(self, hypotheses: list[Hypothesis]) -> None:
        return None

    async def on_findings(self, results: list[ProofResult]) -> None:
        return None


@dataclass
class PipelineResult:
    model: ApplicationModel
    invariants: list[SecurityInvariant] = field(default_factory=list)
    hypotheses: list[Hypothesis] = field(default_factory=list)
    results: list[ProofResult] = field(default_factory=list)
    meter: CostMeter = field(default_factory=CostMeter.from_settings)
    budget_reached: bool = False
    """True when a refinement round was skipped because the spend cap was hit.
    The run still completed with the findings it had."""

    def summary(self) -> dict[str, Any]:
        return {
            "resources": len(self.model.resources),
            "endpoints": len(self.model.endpoints),
            "transitions": len(self.model.transitions),
            "invariants": len(self.invariants),
            "hypotheses": len(self.hypotheses),
            "findings": len(self.results),
            "proven": sum(r.verdict == Verdict.SAT for r in self.results),
            "confirmed": sum(
                r.replay is not None and r.replay.outcome == ReplayOutcome.CONFIRMED
                for r in self.results
            ),
            **self.meter.as_dict(),
            "budget_reached": self.budget_reached,
        }


async def _replay_proven(
    target: ReplayTarget,
    model: ApplicationModel,
    hypotheses: list[Hypothesis],
    invariants: list[SecurityInvariant],
    results: list[ProofResult],
    *,
    index_offset: int,
) -> frozenset[str]:
    """Stage 6: fire each SAT witness at the live target, attaching the evidence
    to its result. Returns endpoints observed to enforce their rule, so later
    rounds refute chains through them up front."""
    enforced: set[str] = set()
    for result in results:
        if result.verdict != Verdict.SAT:
            continue
        hypothesis = hypotheses[result.hypothesis_index - index_offset]
        invariant = match_invariant(hypothesis, invariants)
        if invariant is None:
            continue
        result.replay = await replay(
            model,
            hypothesis,
            invariant,
            target,
            violating_steps=result.witness.violating_steps if result.witness else None,
        )
        enforced.update(result.replay.enforced_endpoints)
    return frozenset(enforced)


async def run_pipeline(
    target_dir: Path,
    target_name: str,
    *,
    replay_enabled: bool = False,
    base_url: str | None = None,
    rounds: int | None = None,
    hooks: PipelineHooks | None = None,
    replay_target: ReplayTarget | None = None,
    meter: CostMeter | None = None,
) -> PipelineResult:
    """Run Stages 1-6. Raises on failure; callers decide how to record that.

    The LLM stages and Z3 are synchronous and are offloaded to threads so a
    caller's event loop (the API's) stays responsive while they run.
    """
    meter = meter or CostMeter.from_settings()
    with metered(meter):
        return await _run(
            target_dir,
            target_name,
            replay_enabled=replay_enabled,
            base_url=base_url,
            rounds=settings.hypothesis_rounds if rounds is None else rounds,
            hooks=hooks or PipelineHooks(),
            replay_target=replay_target,
            meter=meter,
        )


async def _run(
    target_dir: Path,
    target_name: str,
    *,
    replay_enabled: bool,
    base_url: str | None,
    rounds: int,
    hooks: PipelineHooks,
    replay_target: ReplayTarget | None,
    meter: CostMeter,
) -> PipelineResult:
    model = build_application_model(target_dir)
    result = PipelineResult(model=model, meter=meter)
    await hooks.on_model(model)

    await hooks.on_stage("invariants")
    invariants = await asyncio.to_thread(extract_invariants, model)
    result.invariants = invariants
    await hooks.on_invariants(invariants)

    await hooks.on_stage("hypotheses")
    hypotheses = await asyncio.to_thread(generate_hypotheses, model, invariants)
    await hooks.on_hypotheses(hypotheses)

    target: ReplayTarget | None = None
    if replay_enabled:
        target = replay_target or target_for(target_name, base_url)
        if target is None:
            logger.warning("No replay target configured for %r; skipping Stage 6", target_name)
        else:
            try:
                target = await authenticate(target_name, target)
            except Exception as exc:  # noqa: BLE001 — replay then reports the auth failures it sees
                logger.warning(
                    "Replay login for %r failed, replaying unauthenticated: %s", target_name, exc
                )
                await hooks.on_stage("replay_auth_failed", detail=str(exc))

    await hooks.on_stage("solving")
    enforced: frozenset[str] = frozenset()
    results = await asyncio.to_thread(
        prove_all, model, hypotheses, invariants, enforced_endpoints=enforced
    )
    if target is not None:
        await hooks.on_stage("replaying")
        enforced |= await _replay_proven(
            target, model, hypotheses, invariants, results, index_offset=0
        )
    await hooks.on_findings(results)
    result.hypotheses = list(hypotheses)
    result.results = list(results)

    # Counterexample feedback loop: refuted chains from the latest round drive
    # another Stage 3 round, bounded by `rounds`. Stops early once a round
    # produces nothing new to refute.
    latest = list(zip(hypotheses, results, strict=True))
    for round_no in range(2, rounds + 1):
        feedback = [refutation_summary(h, r) for h, r in latest if r.verdict in REFUTED]
        if not feedback:
            break
        await hooks.on_stage("refining", round=round_no)
        try:
            more = await asyncio.to_thread(generate_hypotheses, model, invariants, refuted=feedback)
        except BudgetExceeded as exc:
            # Round 1 already produced proven/refuted findings; losing a
            # refinement round to the cap is a smaller result, not a failure.
            logger.warning("Stopping refinement: %s", exc)
            result.budget_reached = True
            await hooks.on_stage("budget_reached", detail=str(exc))
            break
        if not more:
            break
        await hooks.on_hypotheses(more)

        await hooks.on_stage("solving")
        offset = len(result.hypotheses)
        more_results = await asyncio.to_thread(
            prove_all,
            model,
            more,
            invariants,
            index_offset=offset,
            enforced_endpoints=enforced,
        )
        if target is not None:
            await hooks.on_stage("replaying")
            enforced |= await _replay_proven(
                target, model, more, invariants, more_results, index_offset=offset
            )
        await hooks.on_findings(more_results)

        latest = list(zip(more, more_results, strict=True))
        result.hypotheses += more
        result.results += more_results

    return result
