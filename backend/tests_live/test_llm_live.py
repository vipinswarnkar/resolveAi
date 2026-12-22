"""Claude and Qwen: one tiny structured call each. Cost: a few hundred tokens per test."""

from typing import Literal

import pytest
from pydantic import BaseModel

from app.core.errors import ProviderError
from app.integrations import usage

from .conftest import require


class Kind(BaseModel):
    label: Literal["complaint", "praise", "question"]
    reason: str


SYSTEM = "You classify one customer message. Answer only through the required structure."
PROMPT = "Message: 'My refrigerator stopped cooling after two days and the seller refuses to refund me.'"


def _provider(name, settings):
    from app.integrations.real.llm import ClaudeProvider, QwenProvider

    if name == "claude":
        require(ANTHROPIC_API_KEY=settings.anthropic_api_key, ANTHROPIC_MODEL=settings.anthropic_model)
        return ClaudeProvider(settings)
    require(QWEN_API_KEY=settings.qwen_api_key, QWEN_BASE_URL=settings.qwen_base_url, QWEN_MODEL=settings.qwen_model)
    return QwenProvider(settings)


@pytest.mark.parametrize("name", ["claude", "qwen"])
def test_structured_call_returns_a_validated_schema_and_records_usage(name, settings):
    llm = _provider(name, settings)
    with usage.collect() as calls:
        out = llm.complete_structured(task="live_classify", system=SYSTEM, prompt=PROMPT, schema=Kind)
    assert isinstance(out, Kind)
    assert out.label == "complaint"
    assert len(calls) == 1 and calls[0].ok and calls[0].kind == "llm"
    assert calls[0].input_tokens > 0 and calls[0].output_tokens > 0, "token usage must come from the provider, not be guessed"
    assert calls[0].latency_ms > 0


@pytest.mark.parametrize("name", ["claude", "qwen"])
def test_truncated_answer_fails_loudly_instead_of_being_parsed(name, settings):
    llm = _provider(name, settings)
    llm._max_tokens = 5  # far too small for the structure
    with pytest.raises(ProviderError):
        llm.complete_structured(task="live_truncate", system=SYSTEM, prompt=PROMPT, schema=Kind)
