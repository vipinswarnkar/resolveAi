import json
import re
from typing import Any

import httpx

from app.core.config import Settings
from app.core.errors import ProviderConfigurationError, ProviderError
from app.integrations.base import LLMProvider, T

_JSON_RULES = (
    "Respond with a single JSON object that conforms exactly to the provided JSON schema. "
    "Output JSON only: no prose, no markdown fences. Never invent facts, amounts, dates, "
    "evidence, legal sections or citations that are not present in the input."
)


def _extract_json(text: str) -> Any:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no JSON object found in model output")
    return json.loads(text[start : end + 1])


class _StructuredHTTPLLM(LLMProvider):
    is_simulated = False
    timeout = 90.0

    def _call(self, system: str, user: str) -> str:  # pragma: no cover - network
        raise NotImplementedError

    def complete_structured(
        self, *, task: str, system: str, prompt: str, schema: type[T],
        context: dict[str, Any] | None = None,
    ) -> T:
        schema_json = json.dumps(schema.model_json_schema())
        user = f"{prompt}\n\nJSON schema:\n{schema_json}"
        full_system = f"{system}\n\n{_JSON_RULES}"
        last_err: Exception | None = None
        for attempt in range(2):
            raw = self._call(full_system, user if attempt == 0 else f"{user}\n\nYour previous answer was invalid ({last_err}). Return valid JSON only.")
            try:
                return schema.model_validate(_extract_json(raw))
            except Exception as exc:  # noqa: BLE001 - re-prompt once, then surface
                last_err = exc
        raise ProviderError(f"{self.name} returned invalid structured output for '{task}': {last_err}")


class ClaudeProvider(_StructuredHTTPLLM):
    name = "claude"
    URL = "https://api.anthropic.com/v1/messages"

    def __init__(self, s: Settings) -> None:
        if not s.anthropic_api_key or not s.anthropic_model:
            raise ProviderConfigurationError(
                "ClaudeProvider requires ANTHROPIC_API_KEY and ANTHROPIC_MODEL (MOCK_MODE=false)."
            )
        self._key, self._model = s.anthropic_api_key, s.anthropic_model

    def _call(self, system: str, user: str) -> str:
        try:
            r = httpx.post(
                self.URL,
                headers={"x-api-key": self._key, "anthropic-version": "2023-06-01"},
                json={"model": self._model, "max_tokens": 4096, "system": system,
                      "messages": [{"role": "user", "content": user}]},
                timeout=self.timeout,
            )
            r.raise_for_status()
        except httpx.HTTPError as exc:
            raise ProviderError(f"Claude request failed: {type(exc).__name__}") from exc
        return "".join(b.get("text", "") for b in r.json().get("content", []))


class QwenProvider(_StructuredHTTPLLM):
    """Qwen via any OpenAI-compatible chat endpoint (DashScope compatible mode, vLLM, etc.)."""

    name = "qwen"

    def __init__(self, s: Settings) -> None:
        if not s.qwen_api_key or not s.qwen_base_url or not s.qwen_model:
            raise ProviderConfigurationError(
                "QwenProvider requires QWEN_API_KEY, QWEN_BASE_URL and QWEN_MODEL (MOCK_MODE=false)."
            )
        self._key, self._base, self._model = s.qwen_api_key, s.qwen_base_url.rstrip("/"), s.qwen_model

    def _call(self, system: str, user: str) -> str:
        try:
            r = httpx.post(
                f"{self._base}/chat/completions",
                headers={"Authorization": f"Bearer {self._key}"},
                json={"model": self._model, "temperature": 0.1,
                      "messages": [{"role": "system", "content": system},
                                   {"role": "user", "content": user}]},
                timeout=self.timeout,
            )
            r.raise_for_status()
        except httpx.HTTPError as exc:
            raise ProviderError(f"Qwen request failed: {type(exc).__name__}") from exc
        return r.json()["choices"][0]["message"]["content"]
