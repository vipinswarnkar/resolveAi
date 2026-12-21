import re
from datetime import date

from app.agents.base import AgentContext, BaseAgent
from app.agents.schemas import (
    DraftingAgentInput,
    DraftLLMOutput,
    DraftReferences,
    DraftResult,
    DraftValidation,
)
from app.agents.tools import extractors as ex

NP = "[Not provided]"
DRAFT_TYPES = {"company_complaint", "nch_grievance", "escalation_letter", "follow_up", "commission_prep"}
CHANNEL_DRAFT = {"company_support": "company_complaint", "nch": "nch_grievance",
                 "e_jagriti": "commission_prep"}


def fmt_date(d: date | None) -> str:
    return d.strftime("%d %B %Y") if d else NP


def fmt_money(v: float | None) -> str:
    return f"Rs {v:,.2f}" if v is not None else NP


def _clip(text: str, n: int) -> str:
    """Shorten on a word boundary so quoted clauses never end mid-word."""
    text = " ".join(text.split())
    if len(text) <= n:
        return text
    return text[:n].rsplit(" ", 1)[0].rstrip(",.;:") + "..."


_HARM_WORDS = ("injur", "burn", "hazard", "unsafe", "harm", "fire", "shock", "explod", "hospital")


def _issue_label(category: str) -> str:
    return category.replace("_", " ")


class DraftingAgent(BaseAgent[DraftingAgentInput, DraftResult]):
    name = "drafting"
    title = "Complaint Drafting Agent"
    responsibility = "Generate professional complaint documents from verified facts only."
    instructions = (
        "Write (1) a factual narrative of the issue and (2) a clear resolution request. Use ONLY "
        "the facts provided. Do not invent amounts, dates, evidence, promises or legal references. "
        "Professional, calm, specific tone. First person."
    )
    tools = ["complaint_record", "evidence_analysis", "policy_findings", "rights_findings"]
    input_model = DraftingAgentInput
    output_model = DraftResult

    def run(self, inp: DraftingAgentInput, ctx: AgentContext) -> DraftResult:
        if inp.draft_type not in DRAFT_TYPES:
            raise ValueError(f"Unknown draft type '{inp.draft_type}'")
        f = inp.facts
        llm = ctx.llm.complete_structured(
            task="draft", system=self.system_prompt(),
            prompt=f"Facts: {f.model_dump_json()}\nDraft type: {inp.draft_type}\n"
                   f"Revision note: {inp.revision_note}",
            schema=DraftLLMOutput,
            context={"facts": f.model_dump(mode="json"), "revision_note": inp.revision_note, "draft_type": inp.draft_type},
        )
        body, subject = self._compose(inp, llm, ctx)
        refs = self._references(inp)
        validation = validate_draft(body, inp, simulated=ctx.simulated, today=ctx.today)
        return DraftResult(
            draft_type=inp.draft_type, subject=subject, body=body, references=refs,
            validation=validation, supporting_documents=inp.evidence_filenames,
            verification_status="simulated" if ctx.simulated else "ai_generated",
        )

    # ------------------------------------------------------------------ compose
    def _compose(self, inp: DraftingAgentInput, llm: DraftLLMOutput, ctx: AgentContext):
        f = inp.facts
        who = f.consumer_name or NP
        contact = [f"Email: {f.consumer_email or NP}", f"Phone: {f.consumer_phone or NP}",
                   f"Address: {f.consumer_address or NP}"]
        issue = _issue_label(inp.profile.category)
        ref = f" (Order/Ref: {f.order_reference})" if f.order_reference else ""
        product = f.product_or_service or "product/service"
        txn = [
            f"- Company: {f.company_name}",
            f"- Product / service: {f.product_or_service or NP}",
            f"- Order / booking reference: {f.order_reference or NP}",
            f"- Transaction date: {fmt_date(f.transaction_date)}",
            f"- Amount paid: {fmt_money(f.transaction_amount)}",
        ]
        chron = [f"- {c}" for c in inp.profile.chronology] or [f"- {NP}"]
        evidence = self._evidence_lines(inp)
        policy = self._policy_lines(inp)
        legal = self._legal_lines(inp)
        docs = [f"- {n}" for n in inp.evidence_filenames] or ["- No documents attached yet."]
        t = inp.draft_type

        if t == "company_complaint":
            subject = f"Complaint regarding {issue}: {product}{ref}"
            parts = [
                f"Subject: {subject}", f"To: The Grievance Officer / Customer Support, {f.company_name}",
                f"Date: {fmt_date(ctx.today)}", "", "From:", who, *contact, "",
                "1. Transaction details", *txn, "", "2. Chronology of facts", *chron, "",
                "3. Description of the issue", llm.issue_narrative, "",
                "4. Evidence summary", *evidence, "",
                "5. Relevant company policy", *policy, "",
                "6. Relevant consumer-protection provisions", *legal, "",
                "7. Resolution requested", llm.resolution_request, "",
                "8. Supporting documents", *docs, "",
                "Please acknowledge this complaint in writing and share your grievance reference number.",
                "", "Yours faithfully,", who,
            ]
        elif t == "nch_grievance":
            subject = f"Grievance against {f.company_name}: {issue}"
            parts = [
                f"Grievance against: {f.company_name}", f"Category: {issue}", "",
                "Transaction details", *txn, "",
                "Steps already taken", f"- First contacted the company on: {fmt_date(f.prior_contact_date)}",
                f"- Outcome: {f.prior_contact_summary or 'Unresolved'}", "",
                "Description of the grievance", llm.issue_narrative, "",
                "Evidence available", *evidence, "",
                "Resolution sought", llm.resolution_request, "",
                "Documents to upload", *docs,
            ]
        elif t == "escalation_letter":
            subject = f"Escalation of unresolved complaint: {product}{ref}"
            parts = [
                f"Subject: {subject}", f"To: The Nodal / Appellate Grievance Officer, {f.company_name}",
                f"Date: {fmt_date(ctx.today)}", "", "From:", who, *contact, "",
                f"I first raised this complaint on {fmt_date(f.prior_contact_date)} and it remains "
                "unresolved. I am escalating it for senior review.", "",
                "1. Transaction details", *txn, "", "2. Description of the issue", llm.issue_narrative, "",
                "3. Previous communication", f"- {f.prior_contact_summary or NP}", "",
                "4. Resolution requested", llm.resolution_request, "",
                "If this remains unresolved, I may pursue the remedies available to me, including the "
                "National Consumer Helpline and the appropriate Consumer Commission.", "",
                "Supporting documents", *docs, "", "Yours faithfully,", who,
            ]
        elif t == "follow_up":
            subject = f"Follow-up: unresolved complaint{ref}"
            parts = [
                f"Subject: {subject}", f"To: {f.company_name} Customer Support", f"Date: {fmt_date(ctx.today)}", "",
                f"I wrote to you on {fmt_date(f.prior_contact_date)} regarding {issue} for {product}{ref}, "
                "and have not received a satisfactory resolution.", "",
                llm.resolution_request, "", "Please confirm the status and expected resolution date.", "",
                "Regards,", who,
            ]
        else:  # commission_prep
            subject = f"Consumer Commission filing preparation: {f.company_name}"
            deadline = next((d for d in inp.eligibility.deadlines if d.date), None)
            parts = [
                "CONSUMER COMMISSION FILING PREPARATION DRAFT",
                "This is a preparation aid, NOT a legal filing or legal advice. Review it with a "
                "qualified legal professional before filing on e-Jagriti.", "",
                "1. Parties", f"- Complainant: {who}", *[f"  {c}" for c in contact],
                f"- Opposite party: {f.company_name}", "",
                "2. Jurisdiction (to be verified)", inp.eligibility.forum_note, "",
                "3. Limitation (to be verified)",
                f"- {deadline.label}: {fmt_date(deadline.date)}. {deadline.note}" if deadline else f"- {NP}", "",
                "4. Facts", *txn, "", *chron, "", llm.issue_narrative, "",
                "5. Attempts at resolution",
                f"- Contacted the company on {fmt_date(f.prior_contact_date)}: {f.prior_contact_summary or NP}", "",
                "6. Provisions that may be relevant (to be confirmed with a legal professional)", *legal, "",
                "7. Relief sought", llm.resolution_request, "",
                "8. Annexures", *docs,
            ]
        return "\n".join(parts).strip() + "\n", subject

    @staticmethod
    def _evidence_lines(inp: DraftingAgentInput) -> list[str]:
        lines = []
        for link in inp.evidence.links:
            lines.append(f"- {link.claim} ({link.filename})")
        if not lines:
            lines = [f"- {d.filename} ({d.doc_type})" for d in inp.evidence.documents]
        return list(dict.fromkeys(lines)) or ["- No supporting documents have been attached yet."]

    @staticmethod
    def _policy_lines(inp: DraftingAgentInput) -> list[str]:
        out = []
        for p in inp.policy.findings[:3]:
            tag = " [simulated source]" if p.source.verification_status == "simulated" else ""
            out.append(f'- {p.title}: "{_clip(p.clause_excerpt, 240)}" (Source: {p.source.url or "n/a"}){tag}')
        return out or [f"- {NP}"]

    @staticmethod
    def _legal_lines(inp: DraftingAgentInput) -> list[str]:
        """Substantive provisions only; procedural pointers and product-liability (which needs an
        injury or safety hazard) are left to the investigation view, not the letter."""
        harm = any(w in inp.facts.description.lower() for w in _HARM_WORDS)
        procedural = {"cpa-34", "cpa-35", "cpa-69", "jur-2021", "nch-guidance", "ejagriti-guidance"}
        out = []
        for r in inp.rights.findings:
            if inp.draft_type != "commission_prep" and r.kb_id in procedural:
                continue
            if r.kb_id == "cpa-ch6" and not harm:
                continue
            out.append(f"- {r.provision} ({r.concept})")
        return out[:5] or [f"- {NP}"]

    @staticmethod
    def _references(inp: DraftingAgentInput) -> DraftReferences:
        return DraftReferences(
            evidence=[f"{lk.filename}: {lk.claim}" for lk in inp.evidence.links] or inp.evidence_filenames,
            policy=[{"title": p.title, "url": p.source.url, "status": p.source.verification_status}
                    for p in inp.policy.findings[:5]],
            legal=[{"provision": r.provision, "kb_id": r.kb_id, "url": r.source.url,
                    "status": r.verification_status} for r in inp.rights.findings[:6]],
        )


# ---------------------------------------------------------------------------- validation
_LEGAL_REF = re.compile(r"\b(?:Section|Rule)\s+\d+(?:\(\w+\))*", re.IGNORECASE)
_RS = re.compile(r"(?:₹|Rs\.?|INR)\s*[0-9][0-9,]*(?:\.[0-9]+)?", re.IGNORECASE)


def validate_draft(
    body: str, inp: DraftingAgentInput, *, simulated: bool, today: date
) -> DraftValidation:
    """Deterministic checks that a draft contains nothing the system cannot trace to its inputs."""
    f = inp.facts
    warnings: list[str] = []
    failed = False

    if len(body.strip()) < 200:
        return DraftValidation(status="fail", warnings=["The draft is empty or too short."])

    user_text = " ".join(filter(None, [f.description, f.desired_resolution, f.prior_contact_summary, f.title]))
    policy_text = " ".join(p.clause_excerpt for p in inp.policy.findings)
    allowed_amounts = set(ex.extract_amounts(user_text + " " + policy_text))
    allowed_amounts |= {a for d in inp.evidence.documents for a in d.amounts}
    if f.transaction_amount is not None:
        allowed_amounts.add(float(f.transaction_amount))
    for m in _RS.findall(body):
        for v in ex.extract_amounts(m):
            if v not in allowed_amounts:
                warnings.append(f"Amount '{m.strip()}' in the draft was not found in your records.")

    allowed_dates = set(ex.extract_dates(user_text + " " + policy_text))
    allowed_dates |= {x for d in inp.evidence.documents for x in d.dates}
    for d in (f.transaction_date, f.prior_contact_date):
        if d:
            allowed_dates.add(d.isoformat())
    for dl in inp.eligibility.deadlines:
        if dl.date:
            allowed_dates.add(dl.date.isoformat())
    for p in inp.policy.findings:
        if p.source.retrieved_at:
            allowed_dates.add(p.source.retrieved_at.date().isoformat())
    allowed_dates.add(today.isoformat())  # the letter's own "Date:" header
    for dstr in ex.extract_dates(body):
        if dstr not in allowed_dates:
            warnings.append(f"Date {dstr} in the draft was not found in your records.")

    allowed_refs = " ".join(r.provision for r in inp.rights.findings).lower()
    for ref in set(_LEGAL_REF.findall(body)):
        norm = ref.lower()
        if norm in allowed_refs:
            continue
        if norm in user_text.lower():
            warnings.append(f"'{ref}' comes from your own text and has not been verified.")
        else:
            failed = True
            warnings.append(f"Unsupported legal reference '{ref}' was removed from consideration: "
                            "it is not in the verified knowledge base.")

    if f.company_name.lower() not in body.lower():
        failed = True
        warnings.append("The company name is missing from the draft.")
    if f.transaction_amount is not None and not ex.extract_amounts(body):
        warnings.append("The amount paid does not appear in the draft.")
    if "supporting documents" not in body.lower() and "annexure" not in body.lower() \
            and "documents to upload" not in body.lower() and inp.draft_type != "follow_up":
        warnings.append("The draft has no supporting-documents section.")
    if NP in body:
        warnings.append("Some fields are '[Not provided]'. Fill them in before sending.")
    if any(r.verification_status == "needs_verification" for r in inp.rights.findings):
        warnings.append("Legal references are unverified pointers, not legal advice. Check them "
                        "against the official text.")
    if simulated:
        warnings.append("Policy research and extraction used SIMULATED mock data. Replace with real "
                        "sources before sending.")
    if not inp.evidence_filenames:
        warnings.append("No evidence is attached. Complaints with documents are resolved faster.")

    status = "fail" if failed else ("warn" if warnings else "pass")
    return DraftValidation(status=status, warnings=list(dict.fromkeys(warnings)))
