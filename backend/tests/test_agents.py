"""Each agent is independently testable: plain functions of (validated input, context)."""

from datetime import date, datetime, timezone

import pytest
from pydantic import ValidationError

from app.agents.base import AgentContext
from app.agents.drafting import DraftingAgent, validate_draft
from app.agents.eligibility import EligibilityRoutingAgent
from app.agents.evidence import EvidenceIntelligenceAgent
from app.agents.filing import FilingTrackingAgent
from app.agents.intake import IntakeAgent
from app.agents.policy import PolicyResearchAgent
from app.agents.rights import ConsumerRightsAgent
from app.agents.schemas import (
    ComplaintFacts,
    ConsumerRightsResearch,
    DraftingAgentInput,
    EligibilityAgentInput,
    EligibilityResult,
    EvidenceAgentInput,
    EvidenceAnalysis,
    EvidenceDocInput,
    FilingAgentInput,
    IntakeInput,
    PolicyAgentInput,
    PolicyLLMItem,
    PolicyLLMOutput,
    PolicyResearch,
    RightsAgentInput,
    RightsLLMItem,
    RightsLLMOutput,
)
from app.agents.supervisor import SupervisorAgent
from app.integrations import factory
from app.integrations.base import SearchProvider, SearchResult
from app.integrations.mock.llm import MockLLMProvider
from app.integrations.mock.search import MockSearchProvider
from app.integrations.mock.vector import InMemoryVectorStore, MockEmbeddingProvider
from app.rules import eligibility as rules

TODAY = date(2026, 3, 1)


def ctx(llm=None, search=None) -> AgentContext:
    return AgentContext(
        llm=llm or MockLLMProvider(), search=search or MockSearchProvider(),
        embeddings=MockEmbeddingProvider(), vector_store=InMemoryVectorStore(),
        gov_provider=factory.get_gov_provider, today=TODAY,
    )


def facts(**kw) -> ComplaintFacts:
    base = dict(
        complaint_id="c1", title="Refund refused for defective headphones",
        description="The headphones stopped working in 5 days and Acme refused my refund request.",
        company_name="Acme Electronics Pvt Ltd", product_or_service="Headphones",
        order_reference="OD123456789", category="defective_product", transaction_amount=4999.0,
        transaction_date=date(2025, 12, 15), desired_resolution="Full refund",
        consumer_name="Asha Rao", consumer_email="asha@example.com",
    )
    base.update(kw)
    return ComplaintFacts(**base)


def doc(name, category, text, status="completed", id_="e1"):
    return EvidenceDocInput(evidence_id=id_, filename=name, category=category,
                            extraction_status=status, extracted_text=text)


def profile(**kw):
    return IntakeAgent().run(IntakeInput(facts=facts(**kw)), ctx())


# ----------------------------------------------------------------------------- intake
def test_intake_classifies_and_flags_missing():
    p = profile()
    assert p.category == "defective_product" and p.is_ecommerce
    assert p.verification_status == "simulated"
    assert {m.field for m in p.missing_information} == {"prior_contact_date"}


def test_intake_blocking_rules_are_deterministic():
    p = profile(desired_resolution=None, transaction_amount=None, description="short")
    blocking = {m.field for m in p.missing_information if m.severity == "blocking"}
    assert blocking == {"desired_resolution", "transaction_amount", "description"}
    # no amount needed for unresponsive support
    p = profile(category="unresponsive_support", transaction_amount=None)
    assert "transaction_amount" not in {m.field for m in p.missing_information}


def test_intake_infers_category_when_other():
    p = profile(category="other", title="Netflix keeps billing me", description="My subscription renewed after I cancelled it and I was charged again.")
    assert p.category == "subscription_dispute"


# --------------------------------------------------------------------------- evidence
def test_evidence_extracts_links_and_flags_inconsistencies():
    p = profile()
    docs = [
        doc("invoice.pdf", "invoice",
            "TAX INVOICE Sold by: Other Seller Pvt Ltd Order ID: OD999999999 Date: 20/12/2025 Total Rs 5,499.00"),
        doc("mail.txt", "email", "We are unable to process a refund for this order.", id_="e2"),
    ]
    out = EvidenceIntelligenceAgent().run(EvidenceAgentInput(profile=p, documents=docs), ctx())
    msgs = " | ".join(i.description for i in out.inconsistencies)
    assert "Rs 4,999.00" in msgs and "5,499.00" in msgs          # amount mismatch
    assert "Acme Electronics" in msgs                            # company mismatch
    assert "OD123456789" in msgs                                 # order reference mismatch
    assert any(lk.claim == "The company declined the request" for lk in out.links)
    assert out.overall_strength == "medium"
    assert "a photo or video showing the defect" in out.missing_evidence


def test_evidence_no_documents_and_unreadable_documents():
    p = profile()
    none = EvidenceIntelligenceAgent().run(EvidenceAgentInput(profile=p, documents=[]), ctx())
    assert none.overall_strength == "none" and none.missing_evidence
    bad = EvidenceIntelligenceAgent().run(EvidenceAgentInput(profile=p, documents=[
        doc("scan.pdf", "invoice", "", status="failed")]), ctx())
    assert bad.overall_strength == "low"
    assert bad.documents[0].text_available is False and bad.inconsistencies[0].severity == "info"


def test_evidence_does_not_invent_facts():
    p = profile()
    out = EvidenceIntelligenceAgent().run(EvidenceAgentInput(profile=p, documents=[
        doc("note.txt", "other", "I think I paid some money for it.")]), ctx())
    d = out.documents[0]
    assert d.amounts == [] and d.dates == [] and d.order_ids == [] and d.warranty is None


# ----------------------------------------------------------------------------- policy
def test_policy_findings_have_sources_and_labels():
    out = PolicyResearchAgent().run(PolicyAgentInput(profile=profile()), ctx())
    assert out.is_simulated and out.findings
    for f in out.findings:
        assert f.source.url and f.source.retrieved_at and f.source.verification_status == "simulated"
        assert 0 <= f.confidence <= 1 and f.title.startswith("[SIMULATED]")


class _OneResult(SearchProvider):
    name = "one"

    def search(self, query, *, company=None, max_results=5):
        return [SearchResult(title="Acme Returns", url="https://acme.example/returns",
                             snippet="Returns within 10 days.",
                             content="Acme Returns. Items may be returned within 10 days of delivery.",
                             retrieved_at=datetime.now(timezone.utc), confidence=0.8)]


class _HallucinatingLLM(MockLLMProvider):
    def _task_policy(self, c):
        return {"items": [
            {"result_index": 0, "policy_type": "return", "summary": "x",
             "clause_excerpt": "Returns are accepted for 90 days no questions asked."},
            {"result_index": 99, "policy_type": "refund", "summary": "bad index",
             "clause_excerpt": "n/a"}], "conflicts_or_outdated": []}


def test_policy_agent_rejects_fabricated_clause_and_bad_indexes():
    out = PolicyResearchAgent().run(PolicyAgentInput(profile=profile()),
                                    ctx(llm=_HallucinatingLLM(), search=_OneResult()))
    assert len(out.findings) == 1                      # index 99 dropped
    f = out.findings[0]
    assert "90 days" not in f.clause_excerpt           # fabricated quote replaced with real source text
    assert any("could not be matched" in n for n in f.notes)
    assert out.is_simulated is False and f.source.verification_status == "needs_verification"


def test_policy_no_results():
    class Empty(SearchProvider):
        name = "empty"

        def search(self, *a, **k):
            return []
    out = PolicyResearchAgent().run(PolicyAgentInput(profile=profile()), ctx(search=Empty()))
    assert out.findings == [] and "No policy documents" in out.conflicts_or_outdated[0]


# ------------------------------------------------------------------------------ rights
class _FabricatingLLM(MockLLMProvider):
    def _task_rights(self, c):
        return {"items": [
            {"kb_id": "cpa-2-47", "why_it_may_apply": "ok", "limitations": "l"},
            {"kb_id": "cpa-999", "why_it_may_apply": "Section 999 says...", "limitations": "l"}],
            "uncertainties": []}


def test_rights_cannot_cite_outside_knowledge_base():
    p = profile()
    out = ConsumerRightsAgent().run(RightsAgentInput(profile=p, policy=PolicyResearch()),
                                    ctx(llm=_FabricatingLLM()))
    assert [f.kb_id for f in out.findings] == ["cpa-2-47"]
    assert all(f.verification_status == "needs_verification" for f in out.findings)
    assert any("verif" in u.lower() for u in out.uncertainties)


def test_rights_ecommerce_rules_only_for_online_complaints():
    online = ConsumerRightsAgent().run(
        RightsAgentInput(profile=profile(), policy=PolicyResearch()), ctx())
    assert any(f.kb_id.startswith("ecom") for f in online.findings)
    offline_profile = profile(order_reference=None, description="Bought a fridge at a shop; it is faulty and the dealer will not refund.", title="Faulty fridge from shop")
    offline = ConsumerRightsAgent().run(
        RightsAgentInput(profile=offline_profile.model_copy(update={"is_ecommerce": False}), policy=PolicyResearch()), ctx())
    assert not any(f.kb_id.startswith("ecom") for f in offline.findings)


# ------------------------------------------------------------------ eligibility rules
def test_channel_ladder_rules():
    d = rules.recommend_channel(prior_contact_date=None, nch_submitted_on=None, nch_resolved=False, today=TODAY)
    assert d.channel == "company_support"
    d = rules.recommend_channel(prior_contact_date=date(2026, 2, 27), nch_submitted_on=None, nch_resolved=False, today=TODAY)
    assert d.channel == "company_support" and "2 days" in d.reasons[0]
    d = rules.recommend_channel(prior_contact_date=date(2026, 2, 1), nch_submitted_on=None, nch_resolved=False, today=TODAY)
    assert d.channel == "nch"
    d = rules.recommend_channel(prior_contact_date=date(2026, 1, 1), nch_submitted_on=date(2026, 2, 20), nch_resolved=False, today=TODAY)
    assert d.channel == "nch" and "unresolved" not in d.reasons[0].lower() or d.channel == "nch"
    d = rules.recommend_channel(prior_contact_date=date(2026, 1, 1), nch_submitted_on=date(2026, 1, 10), nch_resolved=False, today=TODAY)
    assert d.channel == "e_jagriti"
    d = rules.recommend_channel(prior_contact_date=date(2026, 1, 1), nch_submitted_on=date(2026, 1, 10), nch_resolved=True, today=TODAY)
    assert d.channel != "e_jagriti"


def test_limitation_and_forum_rules():
    assert rules.limitation_status(date(2025, 12, 15), TODAY) == ("within_period", date(2027, 12, 15))
    assert rules.limitation_status(date(2023, 1, 1), TODAY)[0] == "possibly_expired"
    assert rules.limitation_status(None, TODAY) == ("unknown", None)
    assert rules.add_years(date(2024, 2, 29), 2) == date(2026, 2, 28)
    assert "District" in rules.forum_for_amount(4999)
    assert "State" in rules.forum_for_amount(6_000_000)
    assert "National" in rules.forum_for_amount(30_000_000)
    assert "cannot be determined" in rules.forum_for_amount(None)


def _elig(**kw):
    f = facts(**kw.pop("facts_kw", {}))
    p = IntakeAgent().run(IntakeInput(facts=f), ctx())
    return EligibilityRoutingAgent().run(EligibilityAgentInput(
        facts=f, profile=p, evidence=EvidenceAnalysis(summary="s"), policy=PolicyResearch(),
        rights=ConsumerRightsResearch(), today=TODAY, **kw), ctx())


def test_eligibility_agent_decides_by_rules_not_llm():
    class Rogue(MockLLMProvider):
        def _task_eligibility(self, c):
            return {"explanation": "Go straight to e-Jagriti!"}
    f = facts()
    p = IntakeAgent().run(IntakeInput(facts=f), ctx())
    out = EligibilityRoutingAgent().run(EligibilityAgentInput(
        facts=f, profile=p, evidence=EvidenceAnalysis(summary="s"), policy=PolicyResearch(),
        rights=ConsumerRightsResearch(), today=TODAY), ctx(llm=Rogue()))
    assert out.recommended_channel == "company_support" and out.decided_by == "deterministic_rules"


def test_eligibility_prerequisites_deadlines_and_expiry():
    out = _elig(facts_kw={"transaction_date": date(2023, 1, 5)})
    assert out.limitation_status == "possibly_expired"
    assert any("legal professional" in s for s in out.next_steps)
    esc = _elig(facts_kw={"prior_contact_date": date(2026, 1, 1)}, nch_submitted_on=date(2026, 1, 10))
    assert esc.recommended_channel == "e_jagriti"
    labels = [pr.label for pr in esc.prerequisites]
    assert any("National Consumer Helpline" in lb for lb in labels)
    assert esc.deadlines[0].verification_status == "needs_verification"
    assert "e-Jagriti" not in out.explanation  # NCH and commission stay distinct


# ---------------------------------------------------------------------------- drafting
def _draft_input(draft_type="company_complaint", **kw):
    f = facts(**kw.pop("facts_kw", {}))
    p = IntakeAgent().run(IntakeInput(facts=f), ctx())
    ev = EvidenceIntelligenceAgent().run(EvidenceAgentInput(profile=p, documents=[
        doc("invoice.txt", "invoice", "Sold by: Acme Electronics Pvt Ltd Order ID: OD123456789 Total Rs 4,999.00 Date 15/12/2025")]), ctx())
    pol = PolicyResearchAgent().run(PolicyAgentInput(profile=p), ctx())
    rt = ConsumerRightsAgent().run(RightsAgentInput(profile=p, policy=pol), ctx())
    el = EligibilityRoutingAgent().run(EligibilityAgentInput(
        facts=f, profile=p, evidence=ev, policy=pol, rights=rt, today=TODAY), ctx())
    return DraftingAgentInput(facts=f, profile=p, evidence=ev, policy=pol, rights=rt, eligibility=el,
                              draft_type=draft_type, evidence_filenames=["invoice.txt"], **kw)


@pytest.mark.parametrize("dt", ["company_complaint", "nch_grievance", "escalation_letter", "follow_up", "commission_prep"])
def test_every_draft_type_is_grounded(dt):
    inp = _draft_input(dt, facts_kw={"prior_contact_date": date(2026, 2, 1), "prior_contact_summary": "Emailed twice"})
    out = DraftingAgent().run(inp, ctx())
    assert out.draft_type == dt and out.validation.status != "fail", out.validation.warnings
    assert "Acme Electronics Pvt Ltd" in out.body
    assert "Asha Rao" in out.body or dt == "nch_grievance"
    if dt == "commission_prep":
        assert "NOT a legal filing" in out.body and "Jurisdiction" in out.body


def test_unknown_draft_type_rejected():
    with pytest.raises(ValueError):
        DraftingAgent().run(_draft_input("company_complaint").model_copy(update={"draft_type": "poem"}), ctx())


def test_draft_validator_catches_fabrication():
    inp = _draft_input()
    good = DraftingAgent().run(inp, ctx()).body
    assert validate_draft(good, inp, simulated=False, today=TODAY).status in ("pass", "warn")
    bad = good + "\nPer Section 12 of the Act you owe Rs 50,000 as per my notice dated 3 March 2020."
    v = validate_draft(bad, inp, simulated=False, today=TODAY)
    assert v.status == "fail"
    text = " ".join(v.warnings)
    assert "Section 12" in text and "50,000" in text and "2020-03-03" in text
    assert validate_draft("too short", inp, simulated=False, today=TODAY).status == "fail"
    no_company = good.replace("Acme Electronics Pvt Ltd", "the seller")
    assert validate_draft(no_company, inp, simulated=False, today=TODAY).status == "fail"


def test_draft_does_not_invent_missing_fields():
    out = DraftingAgent().run(_draft_input(facts_kw={"order_reference": None, "transaction_amount": None}), ctx())
    assert "[Not provided]" in out.body and "Rs 4,999" not in out.body.split("Resolution requested")[0].replace("Rs 4,999.00 is documented", "")


def test_product_liability_only_cited_when_harm_described():
    plain = DraftingAgent().run(_draft_input(), ctx()).body
    assert "Product Liability" not in plain
    harm = DraftingAgent().run(_draft_input(facts_kw={"description": "The battery overheated, caught fire and burned my hand. They refused a refund."}), ctx()).body
    assert "Product Liability" in harm


# ----------------------------------------------------------------------------- filing
@pytest.mark.parametrize("channel,url", [("nch", "consumerhelpline.gov.in"), ("e_jagriti", "e-jagriti.gov.in"), ("company_support", "")])
def test_filing_prepares_guidance_and_never_submits(channel, url):
    inp = _draft_input()
    out = FilingTrackingAgent().run(FilingAgentInput(
        facts=inp.facts, channel=channel, approved_draft_text="body", evidence_filenames=["invoice.txt"],
        eligibility=inp.eligibility, today=TODAY), ctx())
    assert out.requires_user_submission is True and out.is_simulated is True
    assert url in out.portal_url and "SIMULATED" in out.note
    assert out.follow_up_plan and out.escalation_recommendation
    joined = " ".join(out.steps).lower()
    if channel != "company_support":
        assert "captcha" in joined or "otp" in joined  # the user completes verification themselves


def test_nch_and_ejagriti_are_not_confused():
    inp = _draft_input()
    mk = lambda ch: FilingTrackingAgent().run(FilingAgentInput(  # noqa: E731
        facts=inp.facts, channel=ch, approved_draft_text="b", eligibility=inp.eligibility, today=TODAY), ctx())
    nch, ej = mk("nch"), mk("e_jagriti")
    assert "pre-litigation" in " ".join(nch.warnings).lower()
    assert "formal consumer commission" in " ".join(ej.warnings).lower()


# -------------------------------------------------------------------------- supervisor
def test_supervisor_routing_is_state_driven():
    s = {}
    order = []
    fields = {"intake": "intake_profile", "evidence": "evidence_analysis", "policy": "policy_findings",
              "rights": "consumer_rights_findings", "eligibility": "eligibility_result", "drafting": "complaint_draft"}
    for _ in range(12):
        nxt = SupervisorAgent.route(s)
        order.append(nxt)
        if nxt in fields:
            s[fields[nxt]] = {"missing_information": []} if nxt == "intake" else {"x": 1}
        elif nxt == "validate":
            s["validation_result"] = {}
        elif nxt == "await_approval":
            s["human_approval"] = {"approved": True}
        elif nxt == "filing":
            s["submission_details"] = {}
        elif nxt == "finalize":
            break
    assert order == ["intake", "evidence", "policy", "rights", "eligibility", "drafting",
                     "validate", "await_approval", "filing", "finalize"]


def test_supervisor_pauses_for_blocking_info_and_stops_on_failure():
    s = {"intake_profile": {"missing_information": [{"field": "x", "severity": "blocking"}]}}
    assert SupervisorAgent.route(s) == "await_info"
    s = {"intake_profile": {"missing_information": [{"field": "x", "severity": "recommended"}]}}
    assert SupervisorAgent.route(s) == "evidence"
    assert SupervisorAgent.route({"workflow_status": "failed"}) == "finalize"
    # never files without approval
    full = {k: {"x": 1} for k in ["evidence_analysis", "policy_findings", "consumer_rights_findings",
                                  "eligibility_result", "complaint_draft", "validation_result"]}
    full["intake_profile"] = {"missing_information": []}
    assert SupervisorAgent.route(full) == "await_approval"


def test_supervisor_validation_flags_problems():
    v = SupervisorAgent.validate({
        "evidence_analysis": {"overall_strength": "none", "inconsistencies": []},
        "policy_findings": {"findings": [], "is_simulated": True},
        "consumer_rights_findings": {"findings": [{"provision": "X", "source": {}, "verification_status": "needs_verification"}]},
        "eligibility_result": {"decided_by": "llm"},
        "complaint_draft": {"validation": {"status": "fail", "warnings": ["bad"]}},
    })
    assert v.passed is False
    sev = {(i.agent, i.severity) for i in v.issues}
    assert ("rights", "critical") in sev and ("eligibility", "critical") in sev and ("drafting", "critical") in sev


# ------------------------------------------------------------------------ misc contracts
def test_agent_schemas_reject_bad_data():
    with pytest.raises(ValidationError):
        EligibilityResult(recommended_channel="court", explanation="x")
    with pytest.raises(ValidationError):
        PolicyLLMItem(result_index=0, policy_type="vibes", summary="x", clause_excerpt="y")
    assert PolicyLLMOutput(items=[]).items == [] and RightsLLMOutput(items=[RightsLLMItem(kb_id="a", why_it_may_apply="b", limitations="c")])


def test_every_agent_describes_itself():
    for cls in (IntakeAgent, EvidenceIntelligenceAgent, PolicyResearchAgent, ConsumerRightsAgent,
                EligibilityRoutingAgent, DraftingAgent, FilingTrackingAgent):
        d = cls.describe()
        assert d["name"] and d["responsibility"] and d["input_schema"] and d["output_schema"]
        assert "Never invent" in cls().system_prompt()


def test_third_party_letters_do_not_address_the_company_as_you():
    kw = {"facts_kw": {"prior_contact_date": date(2026, 2, 1), "prior_contact_summary": "Emailed twice"}}
    nch = DraftingAgent().run(_draft_input("nch_grievance", **kw), ctx()).body
    assert "contacted the company on" in nch and "your team" not in nch
    company = DraftingAgent().run(_draft_input("company_complaint", **kw), ctx()).body
    assert "contacted your team on" in company
