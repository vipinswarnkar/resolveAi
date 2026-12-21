from app.agents.base import AgentContext, BaseAgent
from app.agents.schemas import (
    ComplaintProfile,
    IntakeInput,
    IntakeLLMOutput,
    MissingItem,
)
from app.models.enums import ComplaintCategory

_CATEGORIES = {c.value for c in ComplaintCategory}
# Categories where a monetary amount is needed to assess the claim.
_NO_AMOUNT_NEEDED = {"unresponsive_support", "other"}


class IntakeAgent(BaseAgent[IntakeInput, ComplaintProfile]):
    name = "intake"
    title = "Intake Agent"
    responsibility = "Understand and classify the complaint and identify missing information."
    instructions = (
        "Read the complaint. Classify it into one of: "
        + ", ".join(sorted(_CATEGORIES))
        + ". Write a neutral 2-3 sentence summary and a short chronology using ONLY facts "
        "provided. Decide whether the transaction was online / e-commerce. Suggest up to three "
        "follow-up questions that would strengthen the complaint."
    )
    tools = ["complaint_record"]
    input_model = IntakeInput
    output_model = ComplaintProfile

    def run(self, inp: IntakeInput, ctx: AgentContext) -> ComplaintProfile:
        f = inp.facts
        llm_out = ctx.llm.complete_structured(
            task="intake",
            system=self.system_prompt(),
            prompt=f"Complaint facts (JSON):\n{f.model_dump_json()}\nUser answers: {inp.answers}",
            schema=IntakeLLMOutput,
            context={"facts": f.model_dump(mode="json"), "answers": inp.answers},
        )
        category = llm_out.category if llm_out.category in _CATEGORIES else f.category
        missing = self._missing(f, category)
        return ComplaintProfile(
            company=f.company_name or None,
            product_or_service=f.product_or_service,
            order_reference=f.order_reference,
            transaction_date=f.transaction_date,
            amount=f.transaction_amount,
            category=category,
            desired_resolution=f.desired_resolution,
            summary=llm_out.summary,
            chronology=llm_out.chronology,
            is_ecommerce=llm_out.is_ecommerce,
            missing_information=missing,
            follow_up_questions=llm_out.follow_up_questions[:3],
            confidence=0.7 if not missing else 0.55,
            verification_status="simulated" if ctx.llm.is_simulated else "ai_generated",
        )

    @staticmethod
    def _missing(f, category: str) -> list[MissingItem]:
        """Deterministic completeness rules (the LLM does not decide what is missing)."""
        out: list[MissingItem] = []
        if not f.company_name.strip():
            out.append(MissingItem(field="company_name", severity="blocking",
                                   question="Which company is this complaint against?"))
        if len(f.description.strip()) < 30:
            out.append(MissingItem(field="description", severity="blocking",
                                   question="Please describe what happened in more detail."))
        if not (f.desired_resolution or "").strip():
            out.append(MissingItem(field="desired_resolution", severity="blocking",
                                   question="What outcome do you want (refund, replacement, compensation)?"))
        if f.transaction_amount is None and category not in _NO_AMOUNT_NEEDED:
            out.append(MissingItem(field="transaction_amount", severity="blocking",
                                   question="How much did you pay (in rupees)?"))
        if f.transaction_date is None:
            out.append(MissingItem(field="transaction_date", severity="recommended",
                                   question="On what date did the transaction take place?"))
        if not f.order_reference:
            out.append(MissingItem(field="order_reference", severity="recommended",
                                   question="What is the order / invoice / booking reference?"))
        if f.prior_contact_date is None:
            out.append(MissingItem(field="prior_contact_date", severity="recommended",
                                   question="Have you already contacted the company? If so, when?"))
        return out
