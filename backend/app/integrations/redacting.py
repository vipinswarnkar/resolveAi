"""Provider wrappers that strip high-risk identifiers (see app/security/pii.py) from everything sent to an external
LLM, search engine or embedding service. Applied by the factory around *real* providers only (the mock never leaves the
process) and independent of which concrete provider or SDK is behind it.

Only the outbound text is changed; results come back untouched. ``company`` and structured ``context`` are not sent to
real providers, so they are left alone. Counts (never the values) are logged.
"""
from __future__ import annotations

import logging
from typing import Any, TypeVar

from app.integrations.base import (
    EmbeddingProvider,
    LLMProvider,
    SearchProvider,
    SearchResult,
    ToolCallLog,
    ToolHandler,
    ToolSpec,
)
from app.security.pii import redact_with_report

logger = logging.getLogger("resolveai.pii")
T = TypeVar("T")


def _clean(text: str, where: str) -> str:
    r = redact_with_report(text)
    if r.total:
        logger.info("pii_redacted where=%s counts=%s", where, dict(r.counts))
    return r.text


class _Delegating:
    def __init__(self, inner: Any):
        self.inner = inner

    # ``name`` and ``is_simulated`` are class attributes on the abstract bases, so __getattr__ would never be consulted
    # for them: expose the wrapped provider's values explicitly.
    @property
    def name(self) -> str:  # type: ignore[override]
        return self.inner.name

    @property
    def is_simulated(self) -> bool:  # type: ignore[override]
        return self.inner.is_simulated

    def __getattr__(self, name: str) -> Any:  # model, label, ... (only called when normal lookup fails)
        return getattr(self.inner, name)


class RedactingLLM(_Delegating, LLMProvider):
    def complete_structured(self, *, task: str, system: str, prompt: str, schema: type[T],
                            context: dict[str, Any] | None = None) -> T:
        return self.inner.complete_structured(task=task, system=system, prompt=_clean(prompt, f"llm:{task}"),
                                              schema=schema, context=context)

    def complete_with_tools(self, *, task: str, system: str, prompt: str, tools: list[ToolSpec], handler: ToolHandler,
                            schema: type[T], max_tool_calls: int = 3,
                            context: dict[str, Any] | None = None) -> tuple[T, list[ToolCallLog]]:
        def safe_handler(name: str, args: dict[str, Any]) -> str:
            # the model may echo a redacted-then-guessed value into a tool argument; clean what we send onward
            return handler(name, {k: _clean(v, f"tool:{name}") if isinstance(v, str) else v for k, v in args.items()})

        return self.inner.complete_with_tools(task=task, system=system, prompt=_clean(prompt, f"llm:{task}"), tools=tools,
                                              handler=safe_handler, schema=schema, max_tool_calls=max_tool_calls,
                                              context=context)


class RedactingSearch(_Delegating, SearchProvider):
    def search(self, query: str, *, company: str | None = None, max_results: int = 5) -> list[SearchResult]:
        return self.inner.search(_clean(query, "search"), company=company, max_results=max_results)


class RedactingEmbeddings(_Delegating, EmbeddingProvider):
    def embed(self, texts: list[str]) -> list[list[float]]:
        return self.inner.embed([_clean(t, "embed") for t in texts])

    @property
    def dimension(self) -> int:  # type: ignore[override]
        return self.inner.dimension
