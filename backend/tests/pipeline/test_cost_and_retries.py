"""Spend cap and retry behaviour: the guarantees that keep a run under budget
and stop free-tier 429s from failing a run outright."""

import asyncio
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest
from openai import BadRequestError, RateLimitError
from pydantic import BaseModel

from app.core.config import settings
from app.pipeline import orchestrator
from app.pipeline.cost import BudgetExceeded, CostMeter, metered
from app.pipeline.llm_client import _with_retries, call_structured
from app.pipeline.orchestrator import run_pipeline
from tests.pipeline.solver_fixtures import BOLA, INVARIANTS, MODEL, SAME_ACTOR


def _status_error(cls: type[Exception], code: int) -> Exception:
    request = httpx.Request("POST", "https://llm.test/v1/chat/completions")
    response = httpx.Response(code, request=request)
    return cls("boom", response=response, body=None)  # type: ignore[call-arg]


def test_meter_arithmetic() -> None:
    meter = CostMeter(
        budget_inr=50, price_in_per_m_usd=1.32, price_out_per_m_usd=3.96, usd_to_inr=85
    )
    meter.record(1_000_000, 0)
    assert meter.spent_inr == pytest.approx(1.32 * 85)
    assert meter.calls == 1


def test_check_refuses_call_that_could_cross_budget() -> None:
    meter = CostMeter(
        budget_inr=1.0, price_in_per_m_usd=1.32, price_out_per_m_usd=3.96, usd_to_inr=85
    )
    meter.check(1000, 1000)  # ~₹0.45 worst case: fine
    with pytest.raises(BudgetExceeded):
        meter.check(1000, 16000)  # ~₹5.5 worst case


def test_free_tier_never_trips_budget() -> None:
    meter = CostMeter(budget_inr=0.01, price_in_per_m_usd=0, price_out_per_m_usd=0, usd_to_inr=85)
    meter.check(10**7, 10**7)


def test_retries_rate_limit_then_succeeds() -> None:
    calls: list[int] = []
    sleeps: list[float] = []

    def send() -> str:
        calls.append(1)
        if len(calls) < 3:
            raise _status_error(RateLimitError, 429)
        return "ok"

    assert _with_retries(send, sleep=sleeps.append) == "ok"
    assert len(calls) == 3 and len(sleeps) == 2
    assert sleeps[1] > sleeps[0] * 0.9  # grows (with jitter)


def test_gives_up_after_max_retries(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "llm_max_retries", 3)
    calls: list[int] = []

    def send() -> str:
        calls.append(1)
        raise _status_error(RateLimitError, 429)

    with pytest.raises(RateLimitError):
        _with_retries(send, sleep=lambda _s: None)
    assert len(calls) == 3


def test_does_not_retry_client_errors() -> None:
    calls: list[int] = []

    def send() -> str:
        calls.append(1)
        raise _status_error(BadRequestError, 400)

    with pytest.raises(BadRequestError):
        _with_retries(send, sleep=lambda _s: None)
    assert len(calls) == 1


class _Out(BaseModel):
    value: int


def _fake_client(prompt_tokens: int, completion_tokens: int) -> MagicMock:
    client = MagicMock()
    response = MagicMock()
    response.usage.prompt_tokens = prompt_tokens
    response.usage.completion_tokens = completion_tokens
    response.choices[0].message.tool_calls[0].function.arguments = '{"value": 7}'
    client.chat.completions.create.return_value = response
    return client


def test_call_records_usage_and_caches(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(settings, "llm_cache_dir", str(tmp_path))
    meter = CostMeter(
        budget_inr=50, price_in_per_m_usd=1.32, price_out_per_m_usd=3.96, usd_to_inr=85
    )
    client = _fake_client(1000, 500)
    with metered(meter):
        kwargs: dict[str, Any] = {"tool_name": "t", "tool_description": "d", "client": client}
        assert call_structured("sys", "user", _Out, **kwargs).value == 7
        assert call_structured("sys", "user", _Out, **kwargs).value == 7
    assert client.chat.completions.create.call_count == 1  # second came from the cache
    assert (meter.prompt_tokens, meter.completion_tokens, meter.cached_calls) == (1000, 500, 1)
    sent = client.chat.completions.create.call_args.kwargs
    assert sent["max_tokens"] == settings.llm_max_tokens


def test_budget_stops_refinement_without_failing_run(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_hypotheses(model: Any, invariants: Any, refuted: list[str] | None = None) -> Any:
        if refuted is not None:
            raise BudgetExceeded("cap")
        return [SAME_ACTOR, BOLA]

    monkeypatch.setattr(orchestrator, "build_application_model", lambda _dir: MODEL)
    monkeypatch.setattr(orchestrator, "extract_invariants", lambda _model: INVARIANTS)
    monkeypatch.setattr(orchestrator, "generate_hypotheses", fake_hypotheses)

    result = asyncio.run(run_pipeline(Path("."), "fixture", rounds=3))
    assert result.budget_reached is True
    assert len(result.results) == 2
    assert result.summary()["budget_reached"] is True
