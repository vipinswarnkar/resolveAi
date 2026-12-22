"""Provider usage reaches the database per agent execution, and error types steer the retry logic."""

from app.core.errors import ProviderAuthError, ProviderError
from app.integrations import factory
from app.integrations.mock.llm import MockLLMProvider
from app.integrations.usage import ProviderCall, estimate_cost, record

API = "/api/v1"


class MeteredLLM(MockLLMProvider):
    """Behaves like a real provider as far as accounting goes: reports tokens per call, can fail by type."""

    name = "metered-test"
    is_simulated = True  # still a test double; keeps results labelled simulated

    def __init__(self, fail=None):
        super().__init__()
        self.fail = fail or {}  # task -> (exception factory, times)
        self.attempts: dict[str, int] = {}

    def complete_structured(self, *, task, system, prompt, schema, context=None):
        n = self.attempts[task] = self.attempts.get(task, 0) + 1
        make, times = self.fail.get(task, (None, 0))
        if make and n <= times:
            record(ProviderCall("llm", task, self.name, "m-1", input_tokens=40, output_tokens=0, ok=False,
                                error_type=type(make()).__name__))
            raise make()
        # reuse the deterministic mock's handlers, but report only this double's own metered usage
        result = schema.model_validate(getattr(self, f"_task_{task}")(context or {}))
        record(ProviderCall("llm", task, self.name, "m-1", input_tokens=100, output_tokens=25,
                            cost_usd=estimate_cost(100, 25, 3.0, 15.0), latency_ms=7))
        return result


def _run(client, auth, cid):
    r = client.post(f"{API}/complaints/{cid}/investigate", headers=auth)
    assert r.status_code == 202
    return client.get(f"{API}/complaints/{cid}/investigation", headers=auth).json()


def test_usage_is_stored_per_execution_and_exposed(client, auth, complaint):
    factory.set_override("llm", MeteredLLM())
    inv = _run(client, auth, complaint["id"])
    assert inv["workflow_status"] == "awaiting_approval"

    llm_agents = [e for e in inv["executions"] if e["llm_calls"]]
    assert {e["agent_name"] for e in llm_agents} >= {"intake", "policy", "rights", "eligibility", "drafting"}
    for e in llm_agents:
        assert (e["input_tokens"], e["output_tokens"], e["llm_model"]) == (100 * e["llm_calls"], 25 * e["llm_calls"], "m-1")
        assert e["cost_usd"] == estimate_cost(100, 25, 3.0, 15.0) * e["llm_calls"]  # 0.000675 per call


def test_mock_provider_counts_calls_but_never_invents_tokens_or_cost(client, auth, complaint):
    inv = _run(client, auth, complaint["id"])  # default MockLLMProvider
    intake = next(e for e in inv["executions"] if e["agent_name"] == "intake")
    assert intake["llm_calls"] >= 1 and intake["llm_provider"] == "mock-llm"
    assert intake["input_tokens"] == 0 and intake["output_tokens"] == 0 and intake["cost_usd"] is None


def test_rejected_credentials_fail_fast_and_do_not_burn_three_attempts(client, auth, complaint):
    factory.set_override("llm", MeteredLLM(fail={"policy": (lambda: ProviderAuthError("Claude rejected the credentials"), 99)}))
    inv = _run(client, auth, complaint["id"])
    runs = [e for e in inv["executions"] if e["agent_name"] == "policy"]
    assert [e["status"] for e in runs] == ["failed"]  # one attempt, not three
    assert inv["workflow_status"] == "awaiting_approval"  # policy is non-critical: the run degrades and continues
    assert runs[0]["input_tokens"] == 40  # failed calls still record what they consumed


def test_critical_agent_with_bad_credentials_fails_the_run_after_one_attempt(client, auth, complaint):
    factory.set_override("llm", MeteredLLM(fail={"eligibility": (lambda: ProviderAuthError("rejected"), 99)}))
    inv = _run(client, auth, complaint["id"])
    runs = [e for e in inv["executions"] if e["agent_name"] == "eligibility"]
    assert len(runs) == 1 and inv["workflow_status"] == "failed"
    assert "rejected" in inv["error_message"] or inv["error_message"]


def test_transient_provider_errors_still_retry(client, auth, complaint):
    factory.set_override("llm", MeteredLLM(fail={"policy": (lambda: ProviderError("Claude is unavailable (HTTP 529)"), 2)}))
    inv = _run(client, auth, complaint["id"])
    runs = [e for e in inv["executions"] if e["agent_name"] == "policy"]
    assert [e["status"] for e in runs] == ["failed", "failed", "completed"]
    assert sum(e["input_tokens"] for e in runs) == 40 + 40 + 100  # failed attempts' tokens are kept
