"""Per-run LLM spend: counted from real token usage, capped before each call.

A run gets one `CostMeter`, installed in a contextvar by `metered()`. Every
`call_structured` checks the call's worst case against the budget *before*
sending it, then records what the provider says it actually used. So a run can
never go past its budget: the call that would cross the cap is not sent.

`asyncio.to_thread` copies the current context, so the LLM stages running in
worker threads see the same meter object and add to the same totals.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from app.core.config import settings


class BudgetExceeded(RuntimeError):
    """The next LLM call could push this run over its spend cap, so it wasn't sent."""


@dataclass
class CostMeter:
    budget_inr: float
    price_in_per_m_usd: float
    price_out_per_m_usd: float
    usd_to_inr: float
    prompt_tokens: int = 0
    completion_tokens: int = 0
    calls: int = 0
    cached_calls: int = 0

    @classmethod
    def from_settings(cls, budget_inr: float | None = None) -> "CostMeter":
        price_in, price_out = settings.llm_prices_per_m_usd()
        return cls(
            budget_inr=settings.llm_budget_inr if budget_inr is None else budget_inr,
            price_in_per_m_usd=price_in,
            price_out_per_m_usd=price_out,
            usd_to_inr=settings.usd_to_inr,
        )

    def inr_for(self, prompt_tokens: int, completion_tokens: int) -> float:
        usd = (
            prompt_tokens * self.price_in_per_m_usd + completion_tokens * self.price_out_per_m_usd
        ) / 1_000_000
        return usd * self.usd_to_inr

    @property
    def spent_inr(self) -> float:
        return self.inr_for(self.prompt_tokens, self.completion_tokens)

    def check(self, est_prompt_tokens: int, max_completion_tokens: int) -> None:
        worst = self.inr_for(est_prompt_tokens, max_completion_tokens)
        if self.spent_inr + worst > self.budget_inr:
            raise BudgetExceeded(
                f"LLM budget of ₹{self.budget_inr:.0f} per run reached: ₹{self.spent_inr:.2f} "
                f"spent, and the next call could cost up to ₹{worst:.2f}"
            )

    def record(self, prompt_tokens: int, completion_tokens: int) -> None:
        self.calls += 1
        self.prompt_tokens += prompt_tokens
        self.completion_tokens += completion_tokens

    def as_dict(self) -> dict[str, float | int]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "llm_calls": self.calls,
            "cached_calls": self.cached_calls,
            "llm_cost_inr": round(self.spent_inr, 4),
            "budget_inr": self.budget_inr,
        }


_current: ContextVar[CostMeter | None] = ContextVar("cost_meter", default=None)


def current_meter() -> CostMeter | None:
    return _current.get()


@contextmanager
def metered(meter: CostMeter) -> Iterator[CostMeter]:
    token = _current.set(meter)
    try:
        yield meter
    finally:
        _current.reset(token)


def estimate_tokens(*texts: str) -> int:
    """Deliberately high (3 chars per token rather than ~4), since this feeds
    the budget's worst case."""
    return sum(len(t) for t in texts) // 3 + 16
