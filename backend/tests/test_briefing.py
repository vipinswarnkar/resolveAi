"""The Supervisor's LLM briefing is optional, grounded, and unable to change validation or routing."""

from app.agents.briefing import check_grounding, deterministic_briefing, make_briefing
from app.agents.schemas import SupervisorBriefing, SupervisorValidation, ValidationIssue
from app.integrations import factory
from app.integrations.mock.llm import MockLLMProvider

API = "/api/v1"

STATE = {
    "facts": {"company_name": "Acme Electronics", "transaction_amount": 4999.0, "title": "Refund refused",
              "description": "Paid Rs 4,999 for a phone", "category": "refund_denied"},
    "evidence_analysis": {"documents": [{"amounts": [4999.0]}], "overall_strength": "medium"},
    "consumer_rights_findings": {"findings": [{"provision": "Consumer Protection Act, 2019 - Section 2(47)"}]},
}


def brief(**kw):
    base = dict(headline="Ready for your review.", strengths=[], double_check=[], next_step="Read the draft.")
    return SupervisorBriefing(**{**base, **kw})


def test_grounded_text_passes():
    b = brief(headline="Your Rs 4,999 refund claim is ready.", double_check=["Check Section 2(47) against the official text."])
    assert check_grounding(b, STATE) == []


def test_invented_amount_is_rejected():
    problems = check_grounding(brief(headline="You paid Rs 7,500 for this."), STATE)
    assert problems and "7,500" in problems[0]


def test_invented_legal_section_is_rejected():
    problems = check_grounding(brief(double_check=["See Section 99 of the Act."]), STATE)
    assert problems and "Section 99" in problems[0]


def test_outcome_promises_and_legal_advice_are_rejected():
    for text in ("You will win this case.", "A refund is guaranteed.", "This is legal advice: sue them.",
                 "You are entitled to a full refund."):
        assert check_grounding(brief(next_step=text), STATE), text


class RogueLLM(MockLLMProvider):
    """Returns a briefing that invents an amount and promises success."""

    def complete_structured(self, *, task, system, prompt, schema, context=None):
        if task == "briefing":
            return schema.model_validate({"headline": "You will win and get Rs 90,000.", "strengths": [],
                                          "double_check": [], "next_step": "Relax."})
        return super().complete_structured(task=task, system=system, prompt=prompt, schema=schema, context=context)


class BrokenLLM(MockLLMProvider):
    def complete_structured(self, *, task, system, prompt, schema, context=None):
        if task == "briefing":
            raise RuntimeError("provider down")
        return super().complete_structured(task=task, system=system, prompt=prompt, schema=schema, context=context)


def _run(client, auth, cid):
    assert client.post(f"{API}/complaints/{cid}/investigate", headers=auth).status_code == 202
    return client.get(f"{API}/complaints/{cid}/investigation", headers=auth).json()


def test_briefing_is_present_and_labelled_in_a_normal_run(client, auth, complaint):
    inv = _run(client, auth, complaint["id"])
    val = (inv.get("final_result") or {}).get("validation") or {}
    assert val.get("briefing_source") == "llm"
    assert val["briefing"]["headline"] and val["briefing"]["next_step"]


def test_rogue_briefing_is_replaced_by_deterministic_text_and_does_not_change_validation(client, auth, complaint):
    base = _run(client, auth, complaint["id"])
    base_val = (base.get("final_result") or {}).get("validation") or {}

    factory.set_override("llm", RogueLLM())
    inv = _run(client, auth, complaint["id"])
    val = inv["final_result"]["validation"]
    assert val["briefing_source"] == "deterministic"
    assert "90,000" not in str(val["briefing"]) and "win" not in str(val["briefing"]).lower()
    assert val["passed"] == base_val.get("passed") and val["summary"] == base_val.get("summary")
    assert inv["workflow_status"] == "awaiting_approval"


def test_llm_outage_does_not_block_the_run(client, auth, complaint):
    factory.set_override("llm", BrokenLLM())
    inv = _run(client, auth, complaint["id"])
    assert inv["workflow_status"] == "awaiting_approval"
    assert inv["final_result"]["validation"]["briefing_source"] == "deterministic"


def test_deterministic_briefing_uses_only_validation_issues():
    v = SupervisorValidation(passed=False, summary="1 critical issue(s) found.",
                             issues=[ValidationIssue(severity="critical", message="Draft failed validation: X"),
                                     ValidationIssue(severity="info", message="Simulated.")])
    b = deterministic_briefing(v)
    assert b.headline == v.summary and "Draft failed validation: X" in b.double_check
    assert "before approving" in b.next_step


def test_make_briefing_never_raises():
    class Boom:
        def complete_structured(self, **k):
            raise ValueError("x")

    class Ctx:
        llm = Boom()

    v = SupervisorValidation(passed=True, summary="Ready for your review.")
    b, source = make_briefing(STATE, v, Ctx())
    assert source == "deterministic" and b.headline


def test_briefing_usage_is_recorded_without_adding_an_agent_row(client, auth, complaint):
    inv = _run(client, auth, complaint["id"])
    names = [e["agent_name"] for e in inv["executions"]]
    assert names[0] == "intake" and names[-2:] == ["eligibility", "drafting"] and sorted(names[1:4]) == ["evidence", "policy", "rights"]
    assert len(names) == 6  # no row for the supervisor briefing
    u = inv["final_result"]["validation"]["briefing_usage"]
    assert u["llm_calls"] == 1 and u["input_tokens"] == 0  # mock: a call is counted, tokens are never invented
