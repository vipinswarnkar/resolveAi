"""Agent contract.

Every agent declares: a responsibility, input/output schemas, instructions (system prompt) and
the tools / services it depends on. ``run`` is a plain function of (validated input, context), so
each agent is unit-testable without LangGraph. Retries, status, logging and persistence are done
by the workflow node wrapper (``app.workflows.nodes``), not by the agent.
"""

from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from typing import Any, ClassVar, Generic, TypeVar

from pydantic import BaseModel

from app.integrations.base import (
    EmbeddingProvider,
    GovernmentComplaintProvider,
    LLMProvider,
    SearchProvider,
    VectorStore,
)

InT = TypeVar("InT", bound=BaseModel)
OutT = TypeVar("OutT", bound=BaseModel)

GLOBAL_RULES = (
    "You are one specialist in ResolveAI, an Indian consumer-grievance assistant. "
    "Never invent facts, amounts, dates, evidence, sources or legal sections. "
    "If information is missing, say so. You provide general information, not legal advice."
)


@dataclass
class AgentContext:
    llm: LLMProvider
    search: SearchProvider
    embeddings: EmbeddingProvider
    vector_store: VectorStore
    gov_provider: Callable[[str], GovernmentComplaintProvider]
    today: date

    @property
    def simulated(self) -> bool:
        return bool(self.llm.is_simulated or self.search.is_simulated)


class BaseAgent(ABC, Generic[InT, OutT]):
    name: ClassVar[str]
    title: ClassVar[str]
    responsibility: ClassVar[str]
    instructions: ClassVar[str]
    tools: ClassVar[list[str]] = []
    input_model: ClassVar[type[BaseModel]]
    output_model: ClassVar[type[BaseModel]]
    critical: ClassVar[bool] = True  # if False the workflow degrades gracefully when it fails

    @abstractmethod
    def run(self, inp: InT, ctx: AgentContext) -> OutT: ...

    def system_prompt(self) -> str:
        return f"{GLOBAL_RULES}\n\nRole: {self.title}. {self.responsibility}\n\n{self.instructions}"

    def fallback(self, error: str) -> OutT | None:
        """Output to use when a non-critical agent exhausts its retries. Critical agents: None."""
        return None

    @classmethod
    def describe(cls) -> dict[str, Any]:
        return {
            "name": cls.name,
            "title": cls.title,
            "responsibility": cls.responsibility,
            "tools": cls.tools,
            "critical": cls.critical,
            "input_schema": cls.input_model.__name__,
            "output_schema": cls.output_model.__name__,
        }
