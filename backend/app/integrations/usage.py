"""Per-call provider usage (tokens, latency, estimated cost), collected without changing provider interfaces.

A provider calls :func:`record` after every external call. The workflow wraps each agent execution in
:func:`collect` and persists the totals on the ``agent_executions`` row, so usage is attributable to an agent and an
investigation. Nothing here stores prompts, responses, or credentials.

Cost is an *estimate*: tokens reported by the provider multiplied by the per-million-token prices the operator
configured (``LLM_PRICE_INPUT_PER_MTOK`` / ``LLM_PRICE_OUTPUT_PER_MTOK``). No vendor price list is built in, because
prices change and cannot be verified from this code; with no prices configured the cost is ``None``, never ``0``.
"""

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass

logger = logging.getLogger("resolveai.llm")


@dataclass
class ProviderCall:
    kind: str                      # llm | search | ocr | embedding
    task: str
    provider: str
    model: str | None
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float | None = None
    latency_ms: int = 0
    ok: bool = True
    error_type: str | None = None
    request_id: str | None = None
    retries: int = 0               # extra attempts made by our own HTTP retry loop (SDK-internal LLM retries are not visible)


_collector: ContextVar[list[ProviderCall] | None] = ContextVar("provider_usage_collector", default=None)


@contextmanager
def collect() -> Iterator[list[ProviderCall]]:
    """Collect every provider call made (in this thread/context) while the block runs."""
    calls: list[ProviderCall] = []
    token = _collector.set(calls)
    try:
        yield calls
    finally:
        _collector.reset(token)


def record(call: ProviderCall) -> None:
    sink = _collector.get()
    if sink is not None:
        sink.append(call)
    from app.observability.metrics import metrics

    metrics.provider_call(call.kind, call.provider, call.task, call.ok, call.latency_ms,
                          retries=call.retries, tin=call.input_tokens, tout=call.output_tokens)
    logger.info(
        "provider_call kind=%s task=%s provider=%s model=%s in=%d out=%d cost_usd=%s ms=%d ok=%s error=%s retries=%d request_id=%s",
        call.kind, call.task, call.provider, call.model, call.input_tokens, call.output_tokens,
        "n/a" if call.cost_usd is None else f"{call.cost_usd:.6f}", call.latency_ms, call.ok,
        call.error_type or "-", call.retries, call.request_id or "-",
    )


def estimate_cost(input_tokens: int, output_tokens: int,
                  price_in_per_mtok: float | None, price_out_per_mtok: float | None) -> float | None:
    """USD estimate, or None when either price is not configured."""
    if price_in_per_mtok is None or price_out_per_mtok is None:
        return None
    return round((input_tokens * price_in_per_mtok + output_tokens * price_out_per_mtok) / 1_000_000, 6)


def summarize(calls: list[ProviderCall]) -> dict:
    """Totals for one agent execution. Only successful token counts are summed; failures are counted separately."""
    llm = [c for c in calls if c.kind == "llm"]
    costs = [c.cost_usd for c in llm if c.cost_usd is not None]
    return {
        "llm_provider": llm[-1].provider if llm else None,
        "llm_model": llm[-1].model if llm else None,
        "llm_calls": len(llm),
        "llm_failed_calls": sum(1 for c in llm if not c.ok),
        "input_tokens": sum(c.input_tokens for c in llm),
        "output_tokens": sum(c.output_tokens for c in llm),
        # None unless *every* successful call could be priced; a partial sum would understate the cost.
        "cost_usd": round(sum(costs), 6) if llm and len(costs) == sum(1 for c in llm if c.ok) and costs else None,
        "llm_latency_ms": sum(c.latency_ms for c in llm),
    }


def as_dict(call: ProviderCall) -> dict:
    return asdict(call)
