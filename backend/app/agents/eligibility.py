from app.agents.base import AgentContext, BaseAgent
from app.agents.schemas import (
    Deadline,
    EligibilityAgentInput,
    EligibilityLLMOutput,
    EligibilityResult,
    MissingItem,
    Prerequisite,
)
from app.agents.evidence import PROOF_OF_PURCHASE
from app.integrations.gov_guidance import CHANNEL_LABELS
from app.rules import eligibility as rules


class EligibilityRoutingAgent(BaseAgent[EligibilityAgentInput, EligibilityResult]):
    name = "eligibility"
    title = "Eligibility and Routing Agent"
    responsibility = "Recommend the appropriate grievance channel using deterministic rules, then explain it."
    instructions = (
        "The channel has ALREADY been decided by fixed rules. Explain the decision and its "
        "reasons in plain language. Do not change the channel, invent eligibility rules or "
        "state legal deadlines that were not provided. Keep NCH (pre-litigation helpline) and "
        "e-Jagriti (formal commission proceedings) clearly distinct."
    )
    tools = ["rules_engine"]
    input_model = EligibilityAgentInput
    output_model = EligibilityResult

    def run(self, inp: EligibilityAgentInput, ctx: AgentContext) -> EligibilityResult:
        f = inp.facts
        decision = rules.recommend_channel(
            prior_contact_date=f.prior_contact_date, nch_submitted_on=inp.nch_submitted_on,
            nch_resolved=inp.nch_resolved, today=inp.today,
        )
        lim_status, lim_deadline = rules.limitation_status(f.transaction_date, inp.today)

        cats = {d.doc_type for d in inp.evidence.documents}
        prerequisites = [
            Prerequisite(label="Complaint raised with the company first",
                         met=f.prior_contact_date is not None,
                         note="Recorded." if f.prior_contact_date else
                         "Not yet recorded. Grievance bodies generally expect this."),
            Prerequisite(label="Proof of purchase available", met=bool(cats & PROOF_OF_PURCHASE),
                         note="" if cats & PROOF_OF_PURCHASE else "Upload an invoice, receipt or payment record."),
            Prerequisite(label="Transaction date known", met=f.transaction_date is not None),
            Prerequisite(label="Amount paid known", met=f.transaction_amount is not None),
        ]
        if decision.channel == "e_jagriti":
            prerequisites.append(Prerequisite(
                label="National Consumer Helpline grievance attempted first",
                met=inp.nch_submitted_on is not None))
            prerequisites.append(Prerequisite(
                label="Filing within the limitation period",
                met={"within_period": True, "possibly_expired": False}.get(lim_status),
                note="Verify with the official text; late filings may need an explanation."))

        deadlines: list[Deadline] = []
        if lim_deadline:
            deadlines.append(Deadline(
                label="Indicative limitation date for a consumer commission case", date=lim_deadline,
                note="Two years from the cause of action, approximated using your transaction date. "
                     "Verify the exact rule and the cause-of-action date; consider legal advice."))
        else:
            deadlines.append(Deadline(
                label="Limitation period cannot be assessed",
                note="Provide the transaction date to see an indicative deadline."))

        steps = list(decision.next_steps)
        if lim_status == "possibly_expired":
            steps.append("The transaction may be outside the usual limitation period. A commission "
                         "may still consider a delay for sufficient cause; consult a legal professional.")

        missing = [MissingItem(field="evidence", question=f"Add {m}.", severity="recommended")
                   for m in inp.evidence.missing_evidence]
        missing += [m for m in inp.profile.missing_information if m.severity == "recommended"]

        llm = ctx.llm.complete_structured(
            task="eligibility", system=self.system_prompt(),
            prompt=f"Decision: {decision.channel}. Reasons: {decision.reasons}",
            schema=EligibilityLLMOutput,
            context={"channel_label": CHANNEL_LABELS[decision.channel], "reasons": decision.reasons},
        )
        return EligibilityResult(
            recommended_channel=decision.channel,  # type: ignore[arg-type]
            alternative_channels=decision.alternatives, rationale_points=decision.reasons,
            explanation=llm.explanation, prerequisites=prerequisites, deadlines=deadlines,
            forum_note=rules.forum_for_amount(f.transaction_amount),
            limitation_status=lim_status,  # type: ignore[arg-type]
            next_steps=steps, missing_information=missing,
        )
