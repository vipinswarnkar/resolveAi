from app.agents.base import AgentContext, BaseAgent
from app.agents.schemas import FilingAgentInput, FilingResult, FollowUpPlanItem

_PLANS = {
    "company_support": [
        (7, "Follow up with the company if you have not received a substantive reply."),
        (14, "If still unresolved, prepare an escalation to the National Consumer Helpline."),
    ],
    "nch": [
        (7, "Check the status of your docket on the portal and record any company response."),
        (30, "If unresolved, consider preparing a Consumer Commission filing via e-Jagriti."),
    ],
    "e_jagriti": [
        (15, "Check the portal for notices, hearing dates or orders."),
        (30, "Record any response from the opposite party and update your timeline."),
    ],
}
_ESCALATION = {
    "company_support": "If the company does not resolve this within about 7-14 days, escalate to the "
                       "National Consumer Helpline (pre-litigation).",
    "nch": "If the helpline route does not resolve it after about 30 days, a formal Consumer "
           "Commission case through e-Jagriti may be the next step. Consider legal advice.",
    "e_jagriti": "This is the formal route. Follow the Commission's notices and consider legal advice.",
}


class FilingTrackingAgent(BaseAgent[FilingAgentInput, FilingResult]):
    name = "filing"
    title = "Filing and Tracking Agent"
    responsibility = "Prepare a guided filing package and follow-up plan. Never files on the user's behalf."
    instructions = (
        "Prepare the submission package for the chosen channel. You do NOT submit anything: the "
        "user files on the official portal themselves (login, OTP and CAPTCHA included) and then "
        "records the reference number. Never bypass authentication or CAPTCHA."
    )
    tools = ["government_complaint_provider"]
    input_model = FilingAgentInput
    output_model = FilingResult

    def run(self, inp: FilingAgentInput, ctx: AgentContext) -> FilingResult:
        f = inp.facts
        provider = ctx.gov_provider(inp.channel)
        package = {
            "complaint_id": f.complaint_id, "company_name": f.company_name,
            "product_or_service": f.product_or_service, "order_reference": f.order_reference,
            "transaction_amount": f.transaction_amount,
            "transaction_date": f.transaction_date.isoformat() if f.transaction_date else None,
            "desired_resolution": f.desired_resolution, "draft_text": inp.approved_draft_text,
            "evidence_files": inp.evidence_filenames,
        }
        prep = provider.prepare(package)
        warnings = list(prep.warnings)
        if inp.eligibility.limitation_status == "possibly_expired" and inp.channel == "e_jagriti":
            warnings.append("The transaction may be outside the usual limitation period. Seek legal advice.")
        return FilingResult(
            channel=prep.channel, portal_name=prep.portal_name, portal_url=prep.portal_url,
            is_simulated=prep.is_simulated, steps=prep.steps, checklist=prep.checklist,
            fields=prep.fields, warnings=warnings, note=prep.note,
            follow_up_plan=[FollowUpPlanItem(after_days=d, action=a) for d, a in _PLANS[inp.channel]],
            escalation_recommendation=_ESCALATION[inp.channel], requires_user_submission=True,
        )
