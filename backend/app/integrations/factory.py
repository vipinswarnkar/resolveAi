"""Provider factory.

MOCK_MODE=true  -> mock providers.
MOCK_MODE=false -> real providers; a missing credential raises ProviderConfigurationError (HTTP 503).
There is NO silent fallback from real to mock.
"""


from app.core.config import Settings, get_settings
from app.core.errors import ProviderConfigurationError
from app.integrations.base import (
    EmbeddingProvider,
    GovernmentComplaintProvider,
    LLMProvider,
    NotificationProvider,
    OCRProvider,
    SearchProvider,
    VectorStore,
)
from app.integrations.redacting import RedactingEmbeddings, RedactingLLM, RedactingSearch
from app.integrations.mock.gov import MockGovernmentProvider
from app.integrations.mock.llm import MockLLMProvider
from app.integrations.mock.notify import MockNotificationProvider
from app.integrations.mock.ocr import MockOCRProvider
from app.integrations.mock.search import MockSearchProvider
from app.integrations.mock.vector import InMemoryVectorStore, MockEmbeddingProvider

_overrides: dict[str, object] = {}


def set_override(kind: str, provider: object | None) -> None:
    """Test hook: force a specific provider instance (e.g. a failing MockLLMProvider)."""
    if provider is None:
        _overrides.pop(kind, None)
    else:
        _overrides[kind] = provider


def clear_overrides() -> None:
    _overrides.clear()
    _singletons.clear()


_singletons: dict[str, object] = {}


def _once(key: str, build):
    if key in _overrides:
        return _overrides[key]
    if key not in _singletons:
        _singletons[key] = build()
    return _singletons[key]


def _guard(s: Settings, wrapper, provider):
    """Wrap a real provider so PII is stripped from what it is sent (PII_REDACTION=off disables it)."""
    return wrapper(provider) if s.pii_redaction else provider


def _unknown(kind: str, value: str) -> ProviderConfigurationError:
    return ProviderConfigurationError(f"Unknown {kind} provider '{value}'.")


def _require(kind: str, value: str, supported: tuple[str, ...]) -> None:
    """Selectors with a single real implementation still reject unknown values rather than ignoring them."""
    if value not in supported:
        raise ProviderConfigurationError(
            f"Unknown {kind} provider '{value}'. Supported with MOCK_MODE=false: {', '.join(supported)}.")


def get_llm(s: Settings | None = None) -> LLMProvider:
    s = s or get_settings()

    def build() -> LLMProvider:
        if s.mock_mode:
            return MockLLMProvider()
        from app.integrations.real.llm import ClaudeProvider, QwenProvider

        if s.llm_provider == "claude":
            return _guard(s, RedactingLLM, ClaudeProvider(s))
        if s.llm_provider == "qwen":
            return _guard(s, RedactingLLM, QwenProvider(s))
        raise _unknown("LLM", s.llm_provider)

    return _once("llm", build)  # type: ignore[return-value]


def get_search(s: Settings | None = None) -> SearchProvider:
    s = s or get_settings()

    def build() -> SearchProvider:
        if s.mock_mode:
            return MockSearchProvider()
        from app.integrations.real.search import GoogleSearchProvider, TavilySearchProvider

        if s.search_provider == "tavily":
            return _guard(s, RedactingSearch, TavilySearchProvider(s))
        if s.search_provider == "google":
            return _guard(s, RedactingSearch, GoogleSearchProvider(s))
        raise _unknown("search", s.search_provider)

    return _once("search", build)  # type: ignore[return-value]


def get_ocr(s: Settings | None = None) -> OCRProvider:
    s = s or get_settings()

    def build() -> OCRProvider:
        if s.mock_mode:
            return MockOCRProvider()
        from app.integrations.real.ocr import RealOCRProvider, TesseractOCRProvider

        _require("OCR", s.ocr_provider, ("real", "tesseract"))
        return TesseractOCRProvider(s) if s.ocr_provider == "tesseract" else RealOCRProvider(s)

    return _once("ocr", build)  # type: ignore[return-value]


def get_embeddings(s: Settings | None = None) -> EmbeddingProvider:
    s = s or get_settings()

    def build() -> EmbeddingProvider:
        if s.mock_mode:
            return MockEmbeddingProvider()
        from app.integrations.real.vector import OpenAICompatibleEmbeddingProvider

        _require("embedding", s.embedding_provider, ("real",))
        return _guard(s, RedactingEmbeddings, OpenAICompatibleEmbeddingProvider(s))

    return _once("embeddings", build)  # type: ignore[return-value]


def get_vector_store(s: Settings | None = None) -> VectorStore:
    s = s or get_settings()

    def build() -> VectorStore:
        if s.mock_mode:
            return InMemoryVectorStore()
        from app.integrations.real.vector import QdrantVectorStore

        _require("vector store", s.vector_store_provider, ("qdrant",))
        return QdrantVectorStore(s)

    return _once("vector_store", build)  # type: ignore[return-value]


def get_gov_provider(channel: str, s: Settings | None = None) -> GovernmentComplaintProvider:
    s = s or get_settings()
    if s.mock_mode:
        return MockGovernmentProvider(channel)
    _require("government", s.gov_provider, ("guided",))
    from app.integrations.real.gov import (
        CompanyGuidedProvider,
        EJagratiGuidedSubmissionProvider,
        NCHGuidedSubmissionProvider,
    )

    mapping = {
        "nch": NCHGuidedSubmissionProvider,
        "e_jagriti": EJagratiGuidedSubmissionProvider,
        "company_support": CompanyGuidedProvider,
    }
    if channel not in mapping:
        raise _unknown("government", channel)
    return mapping[channel]()


def get_notifier(s: Settings | None = None) -> NotificationProvider:
    s = s or get_settings()

    def build() -> NotificationProvider:
        from app.integrations.real.notify import (
            ResendNotificationProvider, SMTPNotificationProvider, is_loopback,
        )

        if s.mock_mode:
            # Mock mode never sends mail. The one exception is an explicit opt-in to SMTP on a loopback host
            # (a local test inbox such as Mailpit), so a demo can never mail a real person by accident.
            if s.notify_in_mock_mode and s.smtp_host and is_loopback(s.smtp_host):
                return SMTPNotificationProvider(s)
            return MockNotificationProvider()
        if s.notify_provider == "smtp":
            return SMTPNotificationProvider(s)
        if s.notify_provider == "resend":
            return ResendNotificationProvider(s)
        raise _unknown("notification", s.notify_provider)

    return _once("notifier", build)  # type: ignore[return-value]
