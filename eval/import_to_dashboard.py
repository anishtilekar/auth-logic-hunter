"""Load the saved evaluation runs (CLI JSON) into the dashboard database, so each
one can be opened and inspected in the UI. No LLM calls: this copies results.

Each run is labelled in its target name, e.g. "vampi · fixed build · round 2",
and skipped if a run with that label already exists. Archived dashboard runs
(ours-*-db*.json) are already in the database and are not re-imported.

Usage (from backend/): uv run python ../eval/import_to_dashboard.py
"""

import asyncio
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from app.db.models import Finding, Hypothesis, Invariant, Run, RunStatus
from app.db.session import async_session_factory

RAW = Path(__file__).resolve().parent / "results" / "raw"
SMOKE = Path(__file__).resolve().parent / "results" / "smoke"


def _label(path: Path, data: dict[str, Any]) -> str:
    m = re.match(r"ours-(?P<target>.+?)(?P<fixed>-fixed)?-(?P<n>\d+)$", path.stem)
    if not m:
        return f"{data['target_name']} · smoke test"
    build = "fixed build" if m["fixed"] else "vulnerable build"
    return f"{m['target']} · {build} · round {m['n']}"


def _time(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


async def main() -> None:
    files = sorted(p for p in RAW.glob("ours-*.json") if "-db" not in p.stem)
    files += sorted(SMOKE.glob("*.json"))
    created = []
    async with async_session_factory() as session:
        for path in files:
            data = json.loads(path.read_text(encoding="utf-8"))
            label = _label(path, data)
            exists = await session.scalar(select(Run.id).where(Run.target_name == label))
            if exists:
                continue
            run = Run(
                target_name=label,
                status=RunStatus.COMPLETED,
                application_model=data.get("application_model"),
                replay_enabled=True,
                base_url=data.get("replay_base_url"),
                prompt_tokens=data.get("prompt_tokens") or 0,
                completion_tokens=data.get("completion_tokens") or 0,
                llm_cost_inr=data.get("llm_cost_inr") or 0.0,
                budget_reached=bool(data.get("budget_reached")),
                created_at=_time(data.get("created_at")),
                completed_at=_time(data.get("completed_at")),
            )
            session.add(run)
            await session.flush()
            for inv in data.get("invariants") or []:
                session.add(Invariant(run_id=run.id, data=inv))
            for hyp in data.get("hypotheses") or []:
                session.add(Hypothesis(run_id=run.id, data=hyp))
            for finding in data.get("findings") or []:
                # Severity is derived on read; drop the CLI's copy so it can't go stale.
                session.add(
                    Finding(
                        run_id=run.id, data={k: v for k, v in finding.items() if k != "severity"}
                    )
                )
            created.append((run.id, label))
        await session.commit()
    for run_id, label in created:
        print(f"#{run_id}  {label}  ->  http://127.0.0.1:5173/runs/{run_id}")
    if not created:
        print("nothing new to import")


if __name__ == "__main__":
    asyncio.run(main())
