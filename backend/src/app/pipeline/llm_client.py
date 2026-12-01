"""Shared structured-extraction call used by every LLM-driven pipeline stage.

Structured output goes through forced tool-calling rather than a provider's
native "parse"/JSON-schema helper (e.g. OpenAI's response_format) — tool-calling
is the one mechanism confirmed to work across the configured providers
(OpenRouter's GLM 5.2 and Together.ai's DeepSeek V4 Pro; NVIDIA's build.nvidia.com
DeepSeek V4 Pro endpoint is OpenAI-compatible too but its tool-calling support
isn't yet confirmed — see Settings.llm_env docs); JSON-schema mode isn't
consistently documented across these providers, so it isn't the portable
choice here even though it exists.
"""

import hashlib
import json
import logging
import random
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from openai import APIConnectionError, APIStatusError, OpenAI, RateLimitError
from pydantic import BaseModel

from app.core.config import settings
from app.pipeline.cost import current_meter, estimate_tokens

logger = logging.getLogger(__name__)

# Seconds; doubled per attempt with jitter, capped. Free tiers return 429s in
# bursts lasting tens of seconds, so the cap is deliberately generous.
_BACKOFF_BASE_S = 2.0
_BACKOFF_CAP_S = 60.0


def _retryable(exc: Exception) -> bool:
    if isinstance(exc, RateLimitError | APIConnectionError):
        return True
    return isinstance(exc, APIStatusError) and exc.status_code >= 500


def _with_retries[R](send: Callable[[], R], sleep: Callable[[float], None] = time.sleep) -> R:
    attempts = max(1, settings.llm_max_retries)
    for attempt in range(1, attempts + 1):
        try:
            return send()
        except Exception as exc:
            if attempt == attempts or not _retryable(exc):
                raise
            delay = min(_BACKOFF_CAP_S, _BACKOFF_BASE_S * 2 ** (attempt - 1))
            delay *= random.uniform(0.75, 1.25)
            logger.warning(
                "LLM call failed (%s); retry %d/%d in %.0fs", exc, attempt, attempts - 1, delay
            )
            sleep(delay)
    raise AssertionError("unreachable")


def _cache_path(key_material: dict[str, Any]) -> Path | None:
    if not settings.llm_cache_dir:
        return None
    digest = hashlib.sha256(json.dumps(key_material, sort_keys=True).encode()).hexdigest()
    return Path(settings.llm_cache_dir) / f"{digest}.json"


def _resolve_provider() -> tuple[str, str, str, dict[str, object]]:
    """Returns (base_url, api_key, model, extra_body) for the active environment.

    extra_body carries provider-specific request extensions. NVIDIA's free tier
    hosts DeepSeek V4 Pro as a reasoning model with extended "thinking" on by
    default — NVIDIA's own sample code disables it via chat_template_kwargs,
    and a real run left thinking on took 10+ minutes on that free tier before
    ever returning a tool call. Disabled here specifically for "nvidia" (a
    prototyping tier where speed matters more) — left on for "prod" (Together.ai,
    presumably better-provisioned), where the reasoning quality is worth the
    extra latency for the numbers that actually get reported.
    """
    if settings.llm_env == "prod":
        return settings.together_base_url, settings.together_api_key, settings.together_model, {}
    if settings.llm_env == "nvidia":
        return (
            settings.nvidia_base_url,
            settings.nvidia_api_key,
            settings.nvidia_model,
            {"chat_template_kwargs": {"thinking": False}},
        )
    return settings.openrouter_base_url, settings.openrouter_api_key, settings.openrouter_model, {}


def call_structured[T: BaseModel](
    system: str,
    user: str,
    schema: type[T],
    *,
    tool_name: str,
    tool_description: str,
    client: OpenAI | None = None,
) -> T:
    base_url, api_key, model, extra_body = _resolve_provider()
    # Explicit timeout rather than the SDK's 10-minute default — a background
    # pipeline stage should fail fast and clearly rather than hang near-silently
    # (a run left with defaults sat "running" for 10+ minutes before this fix).
    # Retries are ours (_with_retries), with a longer backoff than the SDK's,
    # so the SDK's own are off to avoid multiplying attempts.
    client = client or OpenAI(base_url=base_url, api_key=api_key, timeout=120.0, max_retries=0)

    tool = {
        "type": "function",
        "function": {
            "name": tool_name,
            "description": tool_description,
            "parameters": schema.model_json_schema(),
        },
    }
    max_tokens = settings.llm_max_tokens

    cache_file = _cache_path(
        {"model": model, "system": system, "user": user, "tool": tool, "max_tokens": max_tokens}
    )
    meter = current_meter()
    if cache_file is not None and cache_file.exists():
        if meter is not None:
            meter.cached_calls += 1
        return schema.model_validate(json.loads(cache_file.read_text(encoding="utf-8")))

    if meter is not None:
        meter.check(estimate_tokens(system, user, json.dumps(tool)), max_tokens)

    # Plain dicts are structurally valid for these TypedDict params at runtime;
    # mypy's overload resolution doesn't narrow them from dict[str, str] /
    # dict[str, Any] without importing every specific TypedDict variant.
    response = _with_retries(
        lambda: client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            tools=[tool],
            tool_choice={"type": "function", "function": {"name": tool_name}},
            max_tokens=max_tokens,
            extra_body=extra_body or None,
        )  # type: ignore[call-overload]
    )
    if meter is not None and response.usage is not None:
        meter.record(response.usage.prompt_tokens, response.usage.completion_tokens)

    message = response.choices[0].message
    if not message.tool_calls:
        raise RuntimeError(
            f"Expected a tool call, got none (finish_reason={response.choices[0].finish_reason})"
        )
    arguments = json.loads(message.tool_calls[0].function.arguments)
    parsed = schema.model_validate(arguments)
    if cache_file is not None:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps(arguments), encoding="utf-8")
    return parsed
