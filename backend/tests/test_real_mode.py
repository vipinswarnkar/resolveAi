"""MOCK_MODE=false must fail loudly when a provider is not configured - never fall back to fakes."""

import pytest

from app.core.config import Settings
from app.core.errors import ProviderConfigurationError
from app.integrations import factory
from app.integrations.mock.llm import MockLLMProvider

BLANK = dict(anthropic_api_key="", qwen_api_key="", qwen_base_url="", tavily_api_key="",
             google_search_api_key="", ocr_api_key="", embedding_api_key="", embedding_base_url="",
             qdrant_api_key="")


def real(**kw) -> Settings:
    return Settings(_env_file=None, mock_mode=False, **{**BLANK, **kw})


@pytest.fixture(autouse=True)
def _fresh():
    factory.clear_overrides()
    yield
    factory.clear_overrides()


def test_claude_without_key_fails():
    from pydantic import BaseModel

    class Out(BaseModel):
        x: int = 1

    with pytest.raises(ProviderConfigurationError, match="(?i)anthropic"):
        factory.get_llm(real(llm_provider="claude")).complete_structured(
            task="t", system="s", prompt="p", schema=Out)


def test_qwen_without_credentials_fails():
    from pydantic import BaseModel

    class Out(BaseModel):
        x: int = 1

    with pytest.raises(ProviderConfigurationError, match="(?i)qwen"):
        factory.get_llm(real(llm_provider="qwen")).complete_structured(
            task="t", system="s", prompt="p", schema=Out)


def test_search_without_key_fails():
    with pytest.raises(ProviderConfigurationError, match="(?i)tavily"):
        factory.get_search(real(search_provider="tavily"))
    with pytest.raises(ProviderConfigurationError):
        factory.get_search(real(search_provider="google"))


def test_ocr_without_key_fails():
    with pytest.raises(ProviderConfigurationError, match="OCR_API_KEY"):
        factory.get_ocr(real())


def test_embeddings_without_config_fails():
    with pytest.raises(ProviderConfigurationError):
        factory.get_embeddings(real())


def test_smtp_without_host_fails():
    with pytest.raises(ProviderConfigurationError, match="SMTP"):
        factory.get_notifier(real(smtp_host=""))


def test_unknown_provider_names_fail():
    with pytest.raises(ProviderConfigurationError):
        factory.get_llm(real(llm_provider="made-up"))
    with pytest.raises(ProviderConfigurationError):
        factory.get_search(real(search_provider="made-up"))
    with pytest.raises(ProviderConfigurationError):
        factory.get_gov_provider("made-up", real())


def test_single_implementation_selectors_reject_unknown_values():
    """OCR/embedding/vector/gov each have one real adapter; a typo must fail, not be silently ignored."""
    with pytest.raises(ProviderConfigurationError, match="(?i)supported"):
        factory.get_ocr(real(ocr_provider="textract", ocr_api_key="k"))
    with pytest.raises(ProviderConfigurationError, match="(?i)supported"):
        factory.get_embeddings(real(embedding_provider="x", embedding_api_key="k", embedding_base_url="http://e", embedding_model="m"))
    with pytest.raises(ProviderConfigurationError, match="(?i)supported"):
        factory.get_vector_store(real(vector_store_provider="pinecone"))
    with pytest.raises(ProviderConfigurationError, match="(?i)supported"):
        factory.get_gov_provider("nch", real(gov_provider="direct_api"))


def test_real_gov_providers_never_claim_a_live_api():
    for ch in ("nch", "e_jagriti", "company_support"):
        p = factory.get_gov_provider(ch, real())
        assert p.is_simulated is False
        with pytest.raises(Exception) as e:
            p.simulate_submit({})
        assert "simulat" in str(e.value).lower() or "not" in str(e.value).lower()


def test_mock_mode_needs_no_keys():
    s = Settings(_env_file=None, mock_mode=True, **BLANK)
    assert isinstance(factory.get_llm(s), MockLLMProvider)
    assert factory.get_llm(s).is_simulated is True


def test_investigation_in_real_mode_without_keys_fails_visibly(client, auth, complaint, monkeypatch):
    """No silent fake data: the request is refused with a configuration error and nothing is recorded as running."""
    import app.core.config as cfg
    from tests.conftest import API

    monkeypatch.setenv("MOCK_MODE", "false")
    for k in ("ANTHROPIC_API_KEY", "TAVILY_API_KEY", "OCR_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    cfg.reset_settings_cache()
    factory.clear_overrides()
    try:
        r = client.post(f"{API}/complaints/{complaint['id']}/investigate", headers=auth)
        assert r.status_code == 503
        assert r.json()["error"]["code"] == "provider_not_configured"
        assert "ANTHROPIC_API_KEY" in r.json()["error"]["message"]
        # nothing was stored that looks like a (fake) result, and nothing is left "running"
        g = client.get(f"{API}/complaints/{complaint['id']}/investigation", headers=auth)
        if g.status_code == 200:
            assert g.json()["workflow_status"] not in ("running", "awaiting_approval", "completed")
            assert not g.json().get("policy_result")
    finally:
        monkeypatch.setenv("MOCK_MODE", "true")
        cfg.reset_settings_cache()
        factory.clear_overrides()


@pytest.mark.skipif(__import__("shutil").which("tesseract") is None, reason="tesseract binary not installed")
def test_tesseract_ocr_needs_no_api_key():
    from app.integrations.real.ocr import TesseractOCRProvider

    factory.clear_overrides()
    assert isinstance(factory.get_ocr(real(ocr_provider="tesseract", ocr_api_key="")), TesseractOCRProvider)
    factory.clear_overrides()


def test_production_real_mode_requires_public_https_frontend_url(monkeypatch):
    import pytest
    from pydantic import ValidationError

    from app.core.config import Settings

    base = dict(app_env="production", mock_mode=False, jwt_secret_key="x" * 40, cors_origins="https://app.example.com")
    for bad in ("http://localhost:5173", "http://app.example.com", "https://localhost"):
        with pytest.raises(ValidationError, match="FRONTEND_BASE_URL"):
            Settings(_env_file=None, frontend_base_url=bad, **base)
    assert Settings(_env_file=None, frontend_base_url="https://app.example.com", **base).frontend_base_url
    # mock mode and development are not affected
    assert Settings(_env_file=None, app_env="production", mock_mode=True, jwt_secret_key="x" * 40, cors_origins="https://a.b")
