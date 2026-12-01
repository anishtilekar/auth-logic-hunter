"""What the dashboard needs to know before starting a run: which targets exist,
where replay would send requests, and which LLM tier and spend cap apply."""

from typing import Any

from fastapi import APIRouter

from app.core.config import settings
from app.core.paths import get_repo_root
from app.pipeline.stage6_replay.targets import TARGETS

router = APIRouter(tags=["meta"])

_DESCRIPTIONS = {
    "crapi": "OWASP crAPI: a deliberately vulnerable multi-service API (Java, Python, Go)",
    "seeded-authz": "Four planted bugs (BOLA, BFLA, state order, race), plus a fixed build",
    "vampi": "VAmPI: small Flask API with a vulnerable/fixed switch (OWASP API Top 10)",
    "seeded-race": "Coupon service with a planted check-then-act race on redeem",
}


@router.get("/meta")
def meta() -> dict[str, Any]:
    targets_dir = get_repo_root() / "targets"
    targets = [
        {
            "name": path.name,
            "description": _DESCRIPTIONS.get(path.name, ""),
            "replay_base_url": TARGETS[path.name].base_url if path.name in TARGETS else None,
        }
        for path in sorted(targets_dir.iterdir())
        if path.is_dir() and (path / "openapi-spec").is_dir()
    ]
    model = {
        "prod": settings.together_model,
        "nvidia": settings.nvidia_model,
        "dev": settings.openrouter_model,
    }[settings.llm_env]
    return {
        "llm_env": settings.llm_env,
        "llm_model": model,
        "budget_inr": settings.llm_budget_inr,
        "hypothesis_rounds": settings.hypothesis_rounds,
        "targets": targets,
    }
