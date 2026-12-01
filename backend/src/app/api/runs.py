import logging
from datetime import UTC, datetime
from typing import Any

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    HTTPException,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.events import publish, subscribe, unsubscribe
from app.api.report import render_report
from app.api.schemas import RunCreate, RunDetail, RunSummary
from app.core.paths import resolve_target
from app.db.models import Finding, Hypothesis, Invariant, Run, RunStatus
from app.db.session import async_session_factory, get_session
from app.pipeline.cost import CostMeter
from app.pipeline.orchestrator import PipelineHooks, run_pipeline
from app.pipeline.severity import with_severity
from app.pipeline.stage1_state_model.schema import ApplicationModel
from app.pipeline.stage2_invariants.schema import SecurityInvariant
from app.pipeline.stage3_hypotheses.schema import Hypothesis as HypothesisSchema
from app.pipeline.stage5_solver.schema import ProofResult

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/runs", tags=["runs"])


@router.post("", response_model=RunSummary, status_code=201)
async def create_run(
    body: RunCreate,
    background_tasks: BackgroundTasks,
    session: AsyncSession = Depends(get_session),
) -> Run:
    run = Run(
        target_name=body.target_name,
        status=RunStatus.PENDING,
        replay_enabled=body.replay,
        base_url=body.base_url,
    )
    session.add(run)
    await session.commit()
    await session.refresh(run)

    background_tasks.add_task(_execute_run, run.id)
    return run


@router.get("", response_model=list[RunSummary])
async def list_runs(session: AsyncSession = Depends(get_session)) -> list[RunSummary]:
    result = await session.execute(
        select(Run).options(selectinload(Run.findings)).order_by(Run.created_at.desc())
    )
    summaries = []
    for run in result.scalars().all():
        counts: dict[str, int] = {}
        for finding in run.findings:
            key = with_severity(finding.data)["severity"]
            counts[key] = counts.get(key, 0) + 1
        summaries.append(
            RunSummary.model_validate(run).model_copy(update={"severity_counts": counts})
        )
    return summaries


def _normalize_model(model: dict[str, Any] | None) -> dict[str, Any] | None:
    """Stored models are raw JSON from whichever phase wrote them, so a run saved
    before a field existed (e.g. race_evidence) would reach the dashboard without
    it. Re-validating fills schema defaults; if an old row no longer validates at
    all, return it unchanged rather than failing the whole run page."""
    if model is None:
        return None
    try:
        return ApplicationModel.model_validate(model).model_dump(mode="json")
    except ValueError:
        logger.warning("stored application model does not match current schema")
        return model


async def _load_run(run_id: int, session: AsyncSession) -> RunDetail:
    run = await session.get(
        Run,
        run_id,
        options=[
            selectinload(Run.invariants),
            selectinload(Run.hypotheses),
            selectinload(Run.findings),
        ],
    )
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    # Findings pair with hypotheses by position, so both lists must come back in
    # insertion order — relationships don't guarantee that on their own.
    return RunDetail(
        id=run.id,
        target_name=run.target_name,
        status=run.status,
        error=run.error,
        created_at=run.created_at,
        completed_at=run.completed_at,
        replay_enabled=run.replay_enabled,
        prompt_tokens=run.prompt_tokens,
        completion_tokens=run.completion_tokens,
        llm_cost_inr=run.llm_cost_inr,
        budget_reached=run.budget_reached,
        application_model=_normalize_model(run.application_model),
        invariants=[inv.data for inv in sorted(run.invariants, key=lambda x: x.id)],
        hypotheses=[h.data for h in sorted(run.hypotheses, key=lambda x: x.id)],
        findings=[with_severity(f.data) for f in sorted(run.findings, key=lambda x: x.id)],
    )


@router.get("/{run_id}", response_model=RunDetail)
async def get_run(run_id: int, session: AsyncSession = Depends(get_session)) -> RunDetail:
    return await _load_run(run_id, session)


@router.get("/{run_id}/report", response_class=HTMLResponse)
async def get_run_report(run_id: int, session: AsyncSession = Depends(get_session)) -> HTMLResponse:
    """Self-contained, shareable HTML report — printable to PDF from the browser."""
    detail = await _load_run(run_id, session)
    return HTMLResponse(render_report(detail.model_dump(mode="json")))


@router.websocket("/{run_id}/events")
async def run_events(websocket: WebSocket, run_id: int) -> None:
    await websocket.accept()

    async with async_session_factory() as session:
        run = await session.get(Run, run_id)
        if run is None:
            await websocket.close(code=4004, reason="Run not found")
            return
        await websocket.send_json(
            {"type": "status", "status": run.status.value, "error": run.error}
        )
        if run.status in (RunStatus.COMPLETED, RunStatus.FAILED):
            await websocket.close()
            return

    queue = subscribe(run_id)
    try:
        while True:
            event = await queue.get()
            await websocket.send_json(event)
            if event.get("type") == "status" and event.get("status") in (
                RunStatus.COMPLETED.value,
                RunStatus.FAILED.value,
            ):
                break
    except WebSocketDisconnect:
        pass
    finally:
        unsubscribe(run_id, queue)


class _DbHooks(PipelineHooks):
    """Persists each stage's output as it lands and streams progress events, so
    the dashboard fills in live and a failed run keeps whatever it finished."""

    def __init__(self, run_id: int, run: Run, session: AsyncSession) -> None:
        self.run_id = run_id
        self.run = run
        self.session = session

    async def on_stage(self, stage: str, **extra: Any) -> None:
        publish(self.run_id, {"type": "stage", "stage": stage, **extra})

    async def on_model(self, model: ApplicationModel) -> None:
        self.run.application_model = model.model_dump(mode="json")
        await self.session.commit()

    async def on_invariants(self, invariants: list[SecurityInvariant]) -> None:
        for inv in invariants:
            self.session.add(Invariant(run_id=self.run_id, data=inv.model_dump(mode="json")))
        await self.session.commit()

    async def on_hypotheses(self, hypotheses: list[HypothesisSchema]) -> None:
        for hyp in hypotheses:
            self.session.add(Hypothesis(run_id=self.run_id, data=hyp.model_dump(mode="json")))
        await self.session.commit()

    async def on_findings(self, results: list[ProofResult]) -> None:
        for res in results:
            self.session.add(Finding(run_id=self.run_id, data=res.model_dump(mode="json")))
        await self.session.commit()


def _record_cost(run: Run, meter: CostMeter) -> None:
    run.prompt_tokens = meter.prompt_tokens
    run.completion_tokens = meter.completion_tokens
    run.llm_cost_inr = round(meter.spent_inr, 4)


async def _execute_run(run_id: int) -> None:
    async with async_session_factory() as session:
        run = await session.get(Run, run_id)
        if run is None:
            return

        run.status = RunStatus.RUNNING
        await session.commit()
        publish(run_id, {"type": "status", "status": RunStatus.RUNNING.value})

        meter = CostMeter.from_settings()
        try:
            outcome = await run_pipeline(
                resolve_target(run.target_name),
                run.target_name,
                replay_enabled=run.replay_enabled,
                base_url=run.base_url,
                hooks=_DbHooks(run_id, run, session),
                meter=meter,
            )
            run.budget_reached = outcome.budget_reached
            _record_cost(run, meter)
            run.status = RunStatus.COMPLETED
            run.completed_at = datetime.now(UTC)
            await session.commit()
            publish(
                run_id,
                {
                    "type": "status",
                    "status": RunStatus.COMPLETED.value,
                    "summary": outcome.summary(),
                },
            )
        except Exception as exc:  # noqa: BLE001 — surfaced to the run record, not swallowed
            logger.exception("Run %s failed", run_id)
            _record_cost(run, meter)  # a failed run still spent what it spent
            run.status = RunStatus.FAILED
            run.error = str(exc)
            run.completed_at = datetime.now(UTC)
            await session.commit()
            publish(run_id, {"type": "status", "status": RunStatus.FAILED.value, "error": str(exc)})
