"""Baseline 2: the same LLM, the same inputs, no solver and no replay.

The model gets exactly what our Stage 2 gets (the application model with its
endpoints and source evidence) and is asked directly for authorization and
business-logic vulnerabilities. Whatever it lists is taken as its claims. This
isolates what the symbolic half of the pipeline adds over the LLM's judgement.

Usage (from backend/): uv run python ../eval/baselines/llm_only.py <target> [--repeats N]
"""

import argparse
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from app.core.config import settings
from app.core.paths import resolve_target
from app.pipeline.cost import CostMeter, metered
from app.pipeline.llm_client import call_structured
from app.pipeline.stage1_state_model.builder import build_application_model
from app.pipeline.stage2_invariants.prompt import build_user_prompt

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import budget

RAW = Path(__file__).resolve().parents[1] / "results" / "raw"

SYSTEM = """You are an expert API security auditor. Given a web API's endpoints, resources \
and static-analysis evidence from its source code, list the authorization and business-logic \
vulnerabilities you believe it has: broken object-level authorization (one user reaching \
another user's object), missing function-level authorization (an unprivileged user reaching a \
privileged action), state-order violations (an operation allowed in a state where it should \
not be), and single-use or race-condition violations (an effect that should happen at most \
once happening twice). Report each as the single endpoint where the violation happens. Report \
only vulnerabilities you think are real."""


class Vulnerability(BaseModel):
    endpoint_key: str = Field(description="Exact endpoint key from the list, e.g. 'GET /a/{id}'")
    kind: Literal["ownership", "role_required", "state_precondition", "single_use"] = Field(
        description="ownership = BOLA/IDOR; role_required = BFLA; state_precondition = "
        "operation allowed in the wrong state; single_use = double-spend / race"
    )
    description: str = Field(description="One sentence: how it is exploited")
    confidence: float = Field(ge=0, le=1)


class Audit(BaseModel):
    vulnerabilities: list[Vulnerability]


def run_once(target: str, repeat: int, build: str = "vulnerable") -> Path:
    model = build_application_model(resolve_target(target))
    meter = CostMeter.from_settings(budget_inr=budget.allowance())
    started = time.monotonic()
    with metered(meter):
        audit = call_structured(
            SYSTEM,
            build_user_prompt(model),
            Audit,
            tool_name="report_vulnerabilities",
            tool_description="Report the vulnerabilities found in this API",
        )
    tag = f"{target}-fixed" if build == "fixed" else target
    budget.record(f"llm-{tag}-{repeat}", meter.spent_inr)
    out = RAW / f"llm-{tag}-{repeat}.json"
    RAW.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(
            {
                "tool": "llm-only",
                "target": target,
                "repeat": repeat,
                # The baseline never contacts the app, so a "fixed" run sees exactly
                # the same input as the vulnerable one; it is labelled for scoring only.
                "build": build,
                "llm_env": settings.llm_env,
                "created_at": datetime.now(UTC).isoformat(),
                "seconds": round(time.monotonic() - started, 1),
                **meter.as_dict(),
                "vulnerabilities": [v.model_dump() for v in audit.vulnerabilities],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(
        f"llm-only {target} #{repeat}: {len(audit.vulnerabilities)} claims, ₹{meter.spent_inr:.2f}"
    )
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("target")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--start", type=int, default=1)
    parser.add_argument("--build", choices=["vulnerable", "fixed"], default="vulnerable")
    args = parser.parse_args()
    for n in range(args.start, args.start + args.repeats):
        run_once(args.target, n, args.build)
