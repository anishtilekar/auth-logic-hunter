"""run_pipeline end to end with the LLM stages stubbed: stage order, hook calls,
and the counterexample round that feeds refuted chains back to Stage 3."""

import asyncio
from pathlib import Path
from typing import Any

import pytest

from app.pipeline import orchestrator
from app.pipeline.orchestrator import PipelineHooks, run_pipeline
from app.pipeline.stage5_solver.schema import Verdict
from tests.pipeline.solver_fixtures import BOLA, INVARIANTS, MODEL, SAME_ACTOR


class Recorder(PipelineHooks):
    def __init__(self) -> None:
        self.events: list[str] = []

    async def on_stage(self, stage: str, **extra: Any) -> None:
        self.events.append(f"stage:{stage}")

    async def on_findings(self, results: list[Any]) -> None:
        self.events.append(f"findings:{len(results)}")


@pytest.fixture
def stubbed(monkeypatch: pytest.MonkeyPatch) -> list[list[str] | None]:
    feedback_seen: list[list[str] | None] = []

    def fake_hypotheses(model: Any, invariants: Any, refuted: list[str] | None = None) -> Any:
        feedback_seen.append(refuted)
        # Round 1: one refuted chain (same actor) + one real BOLA. Round 2: the BOLA again.
        return [SAME_ACTOR, BOLA] if refuted is None else [BOLA]

    monkeypatch.setattr(orchestrator, "build_application_model", lambda _dir: MODEL)
    monkeypatch.setattr(orchestrator, "extract_invariants", lambda _model: INVARIANTS)
    monkeypatch.setattr(orchestrator, "generate_hypotheses", fake_hypotheses)
    return feedback_seen


def test_two_rounds_with_feedback(stubbed: list[list[str] | None]) -> None:
    hooks = Recorder()
    result = asyncio.run(run_pipeline(Path("."), "fixture", rounds=2, hooks=hooks))

    assert [r.verdict for r in result.results] == [Verdict.UNSAT, Verdict.SAT, Verdict.SAT]
    # Round-2 indices continue after round 1, so findings still pair with hypotheses.
    assert [r.hypothesis_index for r in result.results] == [0, 1, 2]
    assert stubbed[0] is None and stubbed[1] and len(stubbed[1]) == 1
    assert hooks.events == [
        "stage:invariants",
        "stage:hypotheses",
        "stage:solving",
        "findings:2",
        "stage:refining",
        "stage:solving",
        "findings:1",
    ]
    assert result.summary()["proven"] == 2


def test_single_round_stops_after_first_solve(stubbed: list[list[str] | None]) -> None:
    result = asyncio.run(run_pipeline(Path("."), "fixture", rounds=1))
    assert len(result.results) == 2
    assert len(stubbed) == 1
