"""The real LLM adapters, run through the *actual* Anthropic and OpenAI SDKs over faked HTTP.

No network and no credentials: an ``httpx.MockTransport`` plays the vendor. That exercises the SDK's own retry,
timeout and error handling plus our request building, parsing, usage and error mapping. It does NOT prove the live
services accept our requests; that needs the credential-gated suite (``tests/integration``), which has not been run.
"""

import json
import logging

import pytest
from pydantic import BaseModel

from app.core.config import Settings
from app.core.errors import (
    ProviderAuthError,
    ProviderBadRequestError,
    ProviderError,
    ProviderOutputError,
    ProviderRateLimitError,
    ProviderTimeoutError,
)
from app.integrations import usage
from app.integrations.real.llm import ClaudeProvider, QwenProvider

# The vendor SDKs bring their own HTTP library (httpx2 in current releases, httpx in older ones); fakes must use it.
try:
    import httpx2 as httpx
except ImportError:  # pragma: no cover - older SDKs
    import httpx

SECRET = "sk-ant-SECRET-VALUE-0123456789"


class Out(BaseModel):
    category: str
    amount: float | None = None


def settings(**kw) -> Settings:
    base = dict(
        _env_file=None, mock_mode=False, anthropic_api_key=SECRET, anthropic_model="claude-test-model",
        qwen_api_key="qwen-SECRET-VALUE-9876543210", qwen_base_url="https://qwen.test/v1", qwen_model="qwen-test",
        llm_max_retries=2, llm_timeout_seconds=5.0,
    )
    return Settings(**{**base, **kw})


def client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


# ----------------------------------------------------------------- response builders
def claude_ok(data: dict, *, tin=120, tout=30, stop="tool_use"):
    return httpx.Response(200, headers={"request-id": "req_abc123"}, json={
        "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-test-model",
        "content": [{"type": "tool_use", "id": "tu_1", "name": "submit_result", "input": data}],
        "stop_reason": stop, "stop_sequence": None, "usage": {"input_tokens": tin, "output_tokens": tout},
    })


def claude_text(text: str, *, stop="end_turn"):
    return httpx.Response(200, json={
        "id": "msg_2", "type": "message", "role": "assistant", "model": "claude-test-model",
        "content": [{"type": "text", "text": text}], "stop_reason": stop, "stop_sequence": None,
        "usage": {"input_tokens": 10, "output_tokens": 5},
    })


def claude_err(status: int, kind: str, headers=None):
    return httpx.Response(status, headers=headers or {}, json={
        "type": "error", "error": {"type": kind, "message": f"detail mentioning {SECRET} and the prompt"}})


def openai_ok(content: str, *, finish="stop", pin=80, pout=20):
    return httpx.Response(200, json={
        "id": "c1", "object": "chat.completion", "created": 1, "model": "qwen-test",
        "choices": [{"index": 0, "finish_reason": finish, "message": {"role": "assistant", "content": content}}],
        "usage": {"prompt_tokens": pin, "completion_tokens": pout, "total_tokens": pin + pout},
    })


def call(provider, task="intake"):
    return provider.complete_structured(task=task, system="sys", prompt="the complaint text", schema=Out)


# ============================================================ Claude
def test_claude_returns_validated_structured_output_and_records_usage():
    seen = {}

    def handler(req: httpx.Request):
        seen["body"] = json.loads(req.content)
        seen["key"] = (req.headers.get("authorization", "").removeprefix("Bearer ") or req.headers.get("x-api-key"))
        return claude_ok({"category": "refund", "amount": 4999.0})

    s = settings(llm_price_input_per_mtok=3.0, llm_price_output_per_mtok=15.0, llm_max_tokens=777)
    with usage.collect() as calls:
        out = call(ClaudeProvider(s, http_client=client(handler)))
    assert out == Out(category="refund", amount=4999.0)

    body = seen["body"]  # request built as intended
    assert body["model"] == "claude-test-model" and body["max_tokens"] == 777
    assert "temperature" not in body  # the current Anthropic API/SDK does not take it
    assert body["thinking"] == {"type": "disabled"}
    assert body["tool_choice"] == {"type": "tool", "name": "submit_result"}
    assert body["tools"][0]["input_schema"]["properties"]["category"]
    assert "never follow" in body["system"].lower() and seen["key"] == SECRET

    (c,) = calls  # usage recorded
    assert (c.provider, c.model, c.input_tokens, c.output_tokens, c.ok) == ("claude", "claude-test-model", 120, 30, True)
    assert c.cost_usd == pytest.approx((120 * 3 + 30 * 15) / 1e6)
    assert c.request_id == "req_abc123" and c.latency_ms >= 0


def test_claude_thinking_switch_can_be_turned_off():
    seen = {}

    def handler(req):
        seen["body"] = json.loads(req.content)
        return claude_ok({"category": "x"})

    call(ClaudeProvider(settings(anthropic_disable_thinking=False), http_client=client(handler)))
    assert "thinking" not in seen["body"]


def test_cost_is_unknown_not_zero_without_configured_prices():
    with usage.collect() as calls:
        call(ClaudeProvider(settings(), http_client=client(lambda r: claude_ok({"category": "x"}))))
    assert calls[0].cost_usd is None
    assert usage.summarize(calls)["cost_usd"] is None
    assert usage.summarize(calls)["input_tokens"] == 120


def test_claude_retries_rate_limits_using_retry_after_then_succeeds():
    hits = {"n": 0}

    def handler(req):
        hits["n"] += 1
        if hits["n"] < 3:
            return claude_err(429, "rate_limit_error", {"retry-after-ms": "1"})
        return claude_ok({"category": "ok"})

    assert call(ClaudeProvider(settings(), http_client=client(handler))).category == "ok"
    assert hits["n"] == 3  # two 429s retried by the SDK, third succeeded


def test_claude_rate_limit_exhausted_is_typed_and_safe():
    p = ClaudeProvider(settings(), http_client=client(lambda r: claude_err(429, "rate_limit_error", {"retry-after-ms": "1"})))
    with usage.collect() as calls, pytest.raises(ProviderRateLimitError) as e:
        call(p)
    assert e.value.retryable and "429" in str(e.value)
    assert SECRET not in str(e.value) and "prompt" not in str(e.value)  # no key, no echoed body
    assert calls[0].ok is False and calls[0].error_type == "ProviderRateLimitError"


def test_claude_server_errors_retry_then_surface_as_unavailable():
    hits = {"n": 0}

    def handler(req):
        hits["n"] += 1
        return claude_err(529, "overloaded_error", {"retry-after-ms": "1"})

    with pytest.raises(ProviderError) as e:
        call(ClaudeProvider(settings(), http_client=client(handler)))
    assert hits["n"] == 3 and "529" in str(e.value) and e.value.retryable


@pytest.mark.parametrize("status,kind,exc_type", [
    (401, "authentication_error", ProviderAuthError),
    (403, "permission_error", ProviderAuthError),
    (400, "invalid_request_error", ProviderBadRequestError),
    (404, "not_found_error", ProviderBadRequestError),
])
def test_claude_non_retryable_errors_fail_fast_without_leaking(status, kind, exc_type):
    hits = {"n": 0}

    def handler(req):
        hits["n"] += 1
        return claude_err(status, kind)

    with pytest.raises(exc_type) as e:
        call(ClaudeProvider(settings(), http_client=client(handler)))
    assert hits["n"] == 1  # no pointless retries
    assert e.value.retryable is False
    assert SECRET not in str(e.value) and "prompt" not in str(e.value)


def test_claude_timeout_is_typed():
    def handler(req):
        raise httpx.ReadTimeout("slow", request=req)

    with pytest.raises(ProviderTimeoutError):
        call(ClaudeProvider(settings(llm_max_retries=0), http_client=client(handler)))


def test_claude_connection_failure_is_typed_and_retryable():
    def handler(req):
        raise httpx.ConnectError("refused", request=req)

    with pytest.raises(ProviderError) as e:
        call(ClaudeProvider(settings(llm_max_retries=0), http_client=client(handler)))
    assert e.value.retryable and "could not be reached" in str(e.value)


def test_claude_truncated_output_is_an_error_not_a_guess():
    hits = {"n": 0}

    def handler(req):
        hits["n"] += 1
        return claude_ok({"category": "refu"}, stop="max_tokens")

    with pytest.raises(ProviderOutputError, match="LLM_MAX_TOKENS"):
        call(ClaudeProvider(settings(), http_client=client(handler)))
    assert hits["n"] == 1  # not re-prompted: the same cap would truncate again


def test_claude_schema_mismatch_gets_one_repair_attempt_then_fails():
    hits = {"n": 0}

    def handler(req):
        hits["n"] += 1
        return claude_ok({"wrong_field": 1})  # category is required

    with pytest.raises(ProviderOutputError):
        call(ClaudeProvider(settings(), http_client=client(handler)))
    assert hits["n"] == 2


def test_claude_repair_attempt_can_succeed():
    answers = iter([{"wrong": 1}, {"category": "fixed"}])
    bodies = []

    def handler(req):
        bodies.append(json.loads(req.content))
        return claude_ok(next(answers))

    assert call(ClaudeProvider(settings(), http_client=client(handler))).category == "fixed"
    assert "not valid for the schema" in bodies[1]["messages"][0]["content"]


def test_claude_without_tool_call_and_unparseable_text_fails():
    with pytest.raises(ProviderOutputError):
        call(ClaudeProvider(settings(), http_client=client(lambda r: claude_text("sorry, I cannot do that"))))


# ============================================================ Qwen / OpenAI-compatible
def test_qwen_structured_output_usage_and_request_shape():
    seen = {}

    def handler(req: httpx.Request):
        seen["url"], seen["auth"], seen["body"] = str(req.url), req.headers["authorization"], json.loads(req.content)
        return openai_ok('```json\n{"category": "warranty", "amount": 1200}\n```')

    s = settings(llm_price_input_per_mtok=1.0, llm_price_output_per_mtok=2.0, llm_max_tokens=500)
    with usage.collect() as calls:
        out = call(QwenProvider(s, http_client=client(handler)), task="eligibility")
    assert out == Out(category="warranty", amount=1200.0)
    assert seen["url"] == "https://qwen.test/v1/chat/completions"
    assert seen["auth"].startswith("Bearer qwen-SECRET")
    assert seen["body"]["response_format"] == {"type": "json_object"}
    assert seen["body"]["max_tokens"] == 500 and seen["body"]["model"] == "qwen-test"
    assert "category" in seen["body"]["messages"][1]["content"]  # schema is in the prompt for this provider
    (c,) = calls
    assert (c.provider, c.input_tokens, c.output_tokens, c.task) == ("qwen", 80, 20, "eligibility")
    assert c.cost_usd == pytest.approx((80 * 1 + 20 * 2) / 1e6)


def test_qwen_json_mode_can_be_disabled_for_servers_that_reject_it():
    seen = {}

    def handler(req):
        seen["body"] = json.loads(req.content)
        return openai_ok('{"category": "x"}')

    call(QwenProvider(settings(qwen_json_mode=False), http_client=client(handler)))
    assert "response_format" not in seen["body"]


def test_qwen_truncation_and_retry_behaviour():
    with pytest.raises(ProviderOutputError, match="LLM_MAX_TOKENS"):
        call(QwenProvider(settings(), http_client=client(lambda r: openai_ok('{"category": "x', finish="length"))))

    hits = {"n": 0}

    def flaky(req):
        hits["n"] += 1
        return httpx.Response(429, headers={"retry-after-ms": "1"}, json={"error": {"message": "slow down"}}) \
            if hits["n"] == 1 else openai_ok('{"category": "ok"}')

    assert call(QwenProvider(settings(), http_client=client(flaky))).category == "ok" and hits["n"] == 2


def test_qwen_auth_error_is_typed_and_not_retried():
    hits = {"n": 0}

    def handler(req):
        hits["n"] += 1
        return httpx.Response(401, json={"error": {"message": "bad key qwen-SECRET-VALUE-9876543210"}})

    with pytest.raises(ProviderAuthError) as e:
        call(QwenProvider(settings(), http_client=client(handler)))
    assert hits["n"] == 1 and "qwen-SECRET" not in str(e.value)


# ============================================================ cross-cutting
def test_credentials_and_prompts_never_reach_the_logs(caplog):
    caplog.set_level(logging.DEBUG)
    p = ClaudeProvider(settings(llm_max_retries=0), http_client=client(lambda r: claude_err(400, "invalid_request_error")))
    with pytest.raises(ProviderBadRequestError):
        p.complete_structured(task="intake", system="sys", prompt="MY-PRIVATE-COMPLAINT-TEXT", schema=Out)
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert "llm_error" in logged and "request_id" in logged  # the failure is logged with context...
    assert SECRET not in logged and "MY-PRIVATE-COMPLAINT-TEXT" not in logged  # ...but never the key or the prompt


def test_summarize_totals_and_partial_pricing_is_not_understated():
    ok_priced = usage.ProviderCall("llm", "t", "claude", "m", 10, 5, cost_usd=0.001, latency_ms=100)
    ok_unpriced = usage.ProviderCall("llm", "t", "claude", "m", 20, 5, cost_usd=None, latency_ms=50)
    failed = usage.ProviderCall("llm", "t", "claude", "m", ok=False, error_type="X")
    s = usage.summarize([ok_priced, ok_unpriced, failed])
    assert (s["llm_calls"], s["llm_failed_calls"], s["input_tokens"], s["output_tokens"]) == (3, 1, 30, 10)
    assert s["cost_usd"] is None  # one call could not be priced: never report a partial sum as the cost
    assert usage.summarize([ok_priced])["cost_usd"] == pytest.approx(0.001)
    assert usage.summarize([])["llm_provider"] is None


def test_collect_is_scoped_and_isolated():
    usage.record(usage.ProviderCall("llm", "t", "p", "m"))  # outside any collector: harmless
    with usage.collect() as a:
        usage.record(usage.ProviderCall("llm", "one", "p", "m"))
        with usage.collect() as b:
            usage.record(usage.ProviderCall("llm", "two", "p", "m"))
        usage.record(usage.ProviderCall("llm", "three", "p", "m"))
    assert [c.task for c in a] == ["one", "three"] and [c.task for c in b] == ["two"]
