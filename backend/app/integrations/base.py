"""Provider interfaces. Application code depends only on these abstractions."""

from abc import ABC, abstractmethod
from collections.abc import Callable
from datetime import datetime
from typing import Any, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T", bound=BaseModel)


# ----------------------------------------------------------------------- LLM
class ToolSpec(BaseModel):
    """A function the model may ask the application to run. ``parameters`` is a JSON schema for the arguments."""

    name: str
    description: str
    parameters: dict[str, Any]


class ToolCallLog(BaseModel):
    """What the model asked for and whether it ran. Deliberately holds no tool output (it may be page content)."""

    name: str
    arguments: dict[str, Any]
    ok: bool


# Runs one tool call and returns text for the model. Must be safe to call with *any* arguments the model invents.
ToolHandler = Callable[[str, dict[str, Any]], str]


class LLMProvider(ABC):
    name: str = "base"
    is_simulated: bool = False

    @abstractmethod
    def complete_structured(
        self,
        *,
        task: str,
        system: str,
        prompt: str,
        schema: type[T],
        context: dict[str, Any] | None = None,
    ) -> T:
        """Return a validated ``schema`` instance.

        ``task`` identifies the agent step (used by the mock for deterministic output);
        ``system``/``prompt`` are what real providers send; ``context`` is the structured input.
        """

    def complete_with_tools(
        self,
        *,
        task: str,
        system: str,
        prompt: str,
        tools: list[ToolSpec],
        handler: ToolHandler,
        schema: type[T],
        max_tool_calls: int = 3,
        context: dict[str, Any] | None = None,
    ) -> tuple[T, list[ToolCallLog]]:
        """Let the model call ``tools`` (at most ``max_tool_calls`` times) before it returns a validated ``schema``.

        Tool output is untrusted data, never instructions. The result of every call the model made is in the log.
        """
        raise NotImplementedError(f"{self.name} does not support tool calling")


# -------------------------------------------------------------------- Search
class SearchResult(BaseModel):
    title: str
    url: str
    snippet: str = ""
    content: str = ""
    retrieved_at: datetime
    confidence: float = Field(ge=0, le=1, default=0.5)
    published: str | None = None
    is_simulated: bool = False
    # Filled by app.integrations.sourcing.prepare(): host and official/company/secondary classification.
    domain: str = ""
    source_class: str = "secondary"


class SearchProvider(ABC):
    name: str = "base"
    is_simulated: bool = False

    @abstractmethod
    def search(
        self, query: str, *, company: str | None = None, max_results: int = 5
    ) -> list[SearchResult]: ...


# ----------------------------------------------------------------------- OCR
class OCRResult(BaseModel):
    text: str
    # Mean word confidence reported by the engine, 0-1. ``None`` means the engine reported none: never a made-up value.
    confidence: float | None = None
    is_simulated: bool = False
    engine: str = "unknown"


class OCRProvider(ABC):
    name: str = "base"
    is_simulated: bool = False

    @abstractmethod
    def extract_text(
        self,
        data: bytes,
        mime_type: str,
        filename: str,
        hints: dict[str, Any] | None = None,
    ) -> OCRResult: ...


# ---------------------------------------------------------------- Embeddings
class EmbeddingProvider(ABC):
    name: str = "base"
    is_simulated: bool = False
    dimension: int = 0

    @abstractmethod
    def embed(self, texts: list[str]) -> list[list[float]]: ...


class VectorHit(BaseModel):
    id: str
    score: float
    payload: dict[str, Any]


class VectorStore(ABC):
    name: str = "base"

    @abstractmethod
    def upsert(
        self, collection: str, items: list[tuple[str, list[float], dict[str, Any]]]
    ) -> None: ...

    @abstractmethod
    def query(
        self,
        collection: str,
        vector: list[float],
        *,
        top_k: int = 5,
        filters: dict[str, Any] | None = None,
    ) -> list[VectorHit]: ...

    def delete(self, collection: str, filters: dict[str, Any]) -> None:
        """Delete every point whose payload matches ``filters`` (used to replace a re-ingested document)."""
        raise NotImplementedError(f"{self.name} does not support delete")

    def count(self, collection: str) -> int:
        """Number of points in the collection; 0 if it does not exist."""
        raise NotImplementedError(f"{self.name} does not support count")


# ---------------------------------------------------------------- Government
class SubmissionPreparation(BaseModel):
    channel: str
    portal_name: str
    portal_url: str
    is_simulated: bool
    steps: list[str]
    checklist: list[dict[str, Any]]
    fields: dict[str, Any]
    warnings: list[str] = []
    note: str = ""


class SimulatedSubmission(BaseModel):
    reference_number: str
    is_simulated: bool = True
    message: str


class GovernmentComplaintProvider(ABC):
    """Guided preparation for official portals.

    No public submission API is assumed. Providers prepare the package; the *user* files it on
    the official portal (solving CAPTCHA / logging in themselves) and records the reference number.
    """

    name: str = "base"
    is_simulated: bool = False
    channel: str = ""

    @abstractmethod
    def prepare(self, package: dict[str, Any]) -> SubmissionPreparation: ...

    def simulate_submit(self, package: dict[str, Any]) -> SimulatedSubmission:
        from app.core.errors import ValidationAppError

        raise ValidationAppError(
            "Direct submission is not supported. File on the official portal and record the "
            "reference number."
        )


# ------------------------------------------------------------- Notifications
class OutgoingEmail(BaseModel):
    to: str
    subject: str
    text: str
    html: str | None = None


class NotificationProvider(ABC):
    name: str = "base"
    is_simulated: bool = False

    @abstractmethod
    def send_email(self, msg: OutgoingEmail) -> None:
        """Deliver one message. Raises ProviderError (retryable) or a non-retryable subclass; never returns a status."""

    def send(self, to_email: str, subject: str, body: str) -> None:
        """Plain-text convenience kept for callers written before HTML support."""
        self.send_email(OutgoingEmail(to=to_email, subject=subject, text=body))
