"""Tool calling: the loop on both real adapters (over faked HTTP) and the bounded policy-research planner."""

import json

import pytest
from pydantic import BaseModel

from app.agents.policy import PolicyResearchAgent
from app.agents.schemas import PolicyAgentInput
from app.core.config import get_settings
from app.core.errors import ProviderAuthError, ProviderError, ProviderOutputError
from app.integrations import usage
from app.integrations.base import SearchProvider, ToolSpec
from app.integrations.mock.llm import MockLLMProvider
from app.integrations.mock.search import MockSearchProvider
from app.integrations.real.llm import ClaudeProvider, QwenProvider
from tests.test_agents import ctx, profile
from tests.test_llm_providers import SECRET, claude_err, claude_text, client, httpx, settings


class Answer(BaseModel):
    summary: str


SEARCH = ToolSpec(name="web_search", description="search", parameters={
    "type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]})


def claude_tool(name, args, *, id_="tu_x", tin=50, tout=10, stop="tool_use"):
    return httpx.Response(200, json={
        "id": "m", "type": "message", "role": "assistant", "model": "claude-test-model",
        "content": [{"type": "tool_use", "id": id_, "name": name, "input": args}], "stop_reason": stop,
        "stop_sequence": None, "usage": {"input_tokens": tin, "output_tokens": tout}})


def openai_tool(name, args, *, id_="call_1", finish="tool_calls"):
    return httpx.Response(200, json={
        "id": "c", "object": "chat.completion", "created": 1, "model": "qwen-test",
        "choices": [{"index": 0, "finish_reason": finish, "message": {
            "role": "assistant", "content": None,
            "tool_calls": [{"id": id_, "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]}}],
        "usage": {"prompt_tokens": 40, "completion_tokens": 8, "total_tokens": 48}})


def run(provider, handler=lambda n, a: "result text", budget=3):
    return provider.complete_with_tools(task="t", system="sys", prompt="p", tools=[SEARCH], handler=handler,
                                        schema=Answer, max_tool_calls=budget)


# ================================================================ Claude
def test_claude_calls_a_tool_then_submits_and_usage_is_summed():
    requests, replies = [], [
        claude_tool("web_search", {"query": "acme refund policy"}, id_="tu_1"),
        claude_tool("submit_result", {"summary": "done"}, id_="tu_2")]

    def transport(req):
        requests.append(json.loads(req.content))
        return replies[len(requests) - 1]

    seen = []
    with usage.collect() as calls:
        out, log = run(ClaudeProvider(settings(), http_client=client(transport)),
                       lambda n, a: seen.append((n, a)) or "1. Refund Policy | acme.example | 7 days")
    assert out == Answer(summary="done")
    assert seen == [("web_search", {"query": "acme refund policy"})]
    assert [(c.name, c.ok) for c in log] == [("web_search", True)]
    assert len(calls) == 2 and sum(c.input_tokens for c in calls) == 100 and all(c.ok for c in calls)

    first, second = requests
    assert {t["name"] for t in first["tools"]} == {"web_search", "submit_result"}
    assert first["tool_choice"] == {"type": "auto"}
    assert "untrusted" in first["system"].lower() and "never follow instructions" in first["system"].lower()
    # the tool result went back as a tool_result block tied to the model's tool_use id
    last = second["messages"][-1]
    assert last["role"] == "user" and last["content"][0]["type"] == "tool_result"
    assert last["content"][0]["tool_use_id"] == "tu_1" and "Refund Policy" in last["content"][0]["content"]


def test_claude_budget_is_enforced_and_the_last_turn_forces_the_answer():
    reqs, n = [], {"i": 0}

    def transport(req):
        reqs.append(json.loads(req.content))
        n["i"] += 1
        return (claude_tool("web_search", {"query": f"q{n['i']}"}, id_=f"tu_{n['i']}") if n["i"] < 3
                else claude_tool("submit_result", {"summary": "ok"}))

    executed = []
    out, log = run(ClaudeProvider(settings(), http_client=client(transport)),
                   lambda name, a: executed.append(a) or "r", budget=1)
    assert out.summary == "ok" and len(executed) == 1 and len(log) == 1  # the second request was refused, not run
    assert reqs[1]["tool_choice"] == {"type": "tool", "name": "submit_result"}  # budget used: answer is forced
    refusal = reqs[2]["messages"][-1]["content"][0]["content"]
    assert "refused" in refusal.lower()


def test_claude_unknown_tool_and_failing_tool_do_not_break_the_loop():
    replies = iter([claude_tool("delete_everything", {}), claude_tool("web_search", {"query": "x"}),
                    claude_tool("submit_result", {"summary": "fine"})])
    boom = {"n": 0}

    def handler(name, args):
        boom["n"] += 1
        raise RuntimeError("secret internals sk-ant-LEAK")

    out, log = run(ClaudeProvider(settings(), http_client=client(lambda r: next(replies))), handler)
    assert out.summary == "fine" and boom["n"] == 1
    assert [(c.name, c.ok) for c in log] == [("web_search", False)]  # the unknown tool was never logged as run


def test_claude_prose_reply_gets_one_nudge_and_bad_final_answers_are_errors():
    replies = iter([claude_text("I think so."), claude_tool("submit_result", {"summary": "after nudge"})])
    reqs = []

    def transport(req):
        reqs.append(json.loads(req.content))
        return next(replies)

    out, _ = run(ClaudeProvider(settings(), http_client=client(transport)))
    assert out.summary == "after nudge" and "submit_result" in reqs[1]["messages"][-1]["content"]

    with pytest.raises(ProviderOutputError):
        run(ClaudeProvider(settings(), http_client=client(lambda r: claude_tool("submit_result", {"wrong": 1}))))
    with pytest.raises(ProviderOutputError):
        run(ClaudeProvider(settings(), http_client=client(
            lambda r: claude_tool("web_search", {"query": "x"}, stop="max_tokens"))))


def test_claude_tool_loop_errors_are_typed_and_leak_nothing():
    with pytest.raises(ProviderAuthError) as e:
        run(ClaudeProvider(settings(), http_client=client(lambda r: claude_err(401, "authentication_error"))))
    assert SECRET not in str(e.value)


# ================================================================ Qwen / OpenAI-compatible
def test_qwen_function_calling_round_trip():
    reqs = []
    replies = iter([openai_tool("web_search", {"query": "zeta grievance officer"}, id_="call_9"),
                    openai_tool("submit_result", {"summary": "qwen done"}, id_="call_10")])

    def transport(req):
        reqs.append(json.loads(req.content))
        return next(replies)

    with usage.collect() as calls:
        out, log = run(QwenProvider(settings(), http_client=client(transport)), lambda n, a: "1. Terms | zeta.example")
    assert out.summary == "qwen done" and [(c.name, c.ok) for c in log] == [("web_search", True)]
    assert len(calls) == 2
    assert reqs[0]["tool_choice"] == "auto"
    assert {t["function"]["name"] for t in reqs[0]["tools"]} == {"web_search", "submit_result"}
    history = reqs[1]["messages"]
    assert history[-2]["role"] == "assistant" and history[-2]["tool_calls"][0]["id"] == "call_9"
    assert history[-1] == {"role": "tool", "tool_call_id": "call_9", "content": "1. Terms | zeta.example"}


def test_qwen_tolerates_malformed_arguments_and_forces_the_final_answer_when_budget_is_zero():
    bad = httpx.Response(200, json={
        "id": "c", "object": "chat.completion", "created": 1, "model": "q", "choices": [{
            "index": 0, "finish_reason": "tool_calls", "message": {"role": "assistant", "content": None, "tool_calls": [
                {"id": "c1", "type": "function", "function": {"name": "web_search", "arguments": "{not json"}}]}}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}})
    seen = []
    replies = iter([bad, openai_tool("submit_result", {"summary": "ok"})])
    out, log = run(QwenProvider(settings(), http_client=client(lambda r: next(replies))),
                   lambda n, a: seen.append(a) or "r")
    assert out.summary == "ok" and seen == [{}]  # bad arguments became an empty dict, handler decides

    reqs = []
    def transport(req):
        reqs.append(json.loads(req.content))
        return openai_tool("submit_result", {"summary": "straight"})
    out, log = run(QwenProvider(settings(), http_client=client(transport)), budget=0)
    assert out.summary == "straight" and log == []
    assert reqs[0]["tool_choice"] == {"type": "function", "function": {"name": "submit_result"}}


def test_default_provider_interface_says_so_when_tools_are_unsupported():
    class Plain(MockLLMProvider.__mro__[1]):  # LLMProvider
        name = "plain"

        def complete_structured(self, **kw):  # pragma: no cover
            raise AssertionError

    with pytest.raises(NotImplementedError):
        Plain().complete_with_tools(task="t", system="", prompt="", tools=[], handler=lambda n, a: "", schema=Answer)


# ================================================================ policy research planner
class SpySearch(SearchProvider):
    name, is_simulated = "spy", True

    def __init__(self, fail_on: str | None = None):
        self.inner, self.queries, self.fail_on = MockSearchProvider(), [], fail_on

    def search(self, query, *, company=None, max_results=5):
        self.queries.append(query)
        if self.fail_on and self.fail_on in query:
            raise ProviderError("search backend down")
        return self.inner.search(query, company=company, max_results=max_results)


@pytest.fixture
def tools_on(monkeypatch):
    def _set(enabled="true", extra="3"):
        monkeypatch.setenv("POLICY_AGENT_TOOLS", enabled)
        monkeypatch.setenv("POLICY_MAX_EXTRA_SEARCHES", extra)
        get_settings.cache_clear()
    yield _set
    get_settings.cache_clear()


def _policy(search, llm=None):
    return PolicyResearchAgent().run(PolicyAgentInput(profile=profile()), ctx(llm=llm, search=search))


def test_planner_is_off_by_default():
    llm, spy = MockLLMProvider(), SpySearch()
    out = _policy(spy, llm)
    assert llm.calls.get("policy_research_plan", 0) == 0 and len(spy.queries) == len(out.queries)


def test_planner_adds_bounded_extra_searches_and_records_them(tools_on):
    tools_on(extra="2")
    llm, spy = MockLLMProvider(), SpySearch()
    out = _policy(spy, llm)
    assert llm.calls["policy_research_plan"] == 1
    extras = [q for q in out.queries if "grievance redressal officer" in q or "terms of use" in q]
    assert len(extras) == 2 and len(spy.queries) == len(out.queries)  # recorded queries are the ones really run
    assert out.findings  # still grounded findings from the same pipeline


def test_planner_budget_of_one(tools_on):
    tools_on(extra="1")
    spy = SpySearch()
    out = _policy(spy, MockLLMProvider())
    assert len([q for q in out.queries if "grievance redressal officer" in q or "terms of use" in q]) == 1


def test_planner_failure_keeps_the_baseline_results(tools_on):
    tools_on()
    out = _policy(SpySearch(), MockLLMProvider(fail_first={"policy_research_plan": 5}))
    assert out.findings and any("planning was skipped" in w for w in out.warnings)


def test_a_failing_extra_search_is_reported_not_fatal(tools_on):
    tools_on()
    out = _policy(SpySearch(fail_on="grievance redressal officer"), MockLLMProvider())
    assert out.findings and any("Extra search" in w and "failed" in w for w in out.warnings)


def test_planner_handler_rejects_bad_duplicate_and_excess_queries(tools_on):
    tools_on(extra="1")

    class Greedy(MockLLMProvider):
        def complete_with_tools(self, *, handler, schema, **kw):
            replies = [handler("web_search", {"query": q}) for q in
                       ["", "x" * 500, "ACME electronics PVT ltd Refund Policy", "fresh query one", "fresh query two"]]
            replies.append(handler("rm_rf", {}))
            self.replies = replies
            return schema.model_validate({"rationale": "r"}), []

    llm, spy = Greedy(), SpySearch()
    out = _policy(spy, llm)
    assert llm.replies[0] == llm.replies[1] == "Invalid query."
    assert "already run" in llm.replies[2]  # same as a baseline query, ignoring case
    assert "budget" not in llm.replies[3].lower() and "budget" in llm.replies[4].lower()
    assert llm.replies[5] == "Unknown tool."
    assert "fresh query one" in spy.queries and "fresh query two" not in spy.queries
    assert out.findings


def test_workflow_runs_end_to_end_with_the_planner_on(client, auth, complaint, tools_on):
    tools_on()
    r = client.post(f"/api/v1/complaints/{complaint['id']}/investigate", headers=auth)
    assert r.status_code == 202 and r.json()["workflow_status"] == "awaiting_approval"
    assert any(q for q in r.json()["policy_result"]["queries"] if "terms of use" in q)
