from app.agents.base import AgentContext, BaseAgent
from app.agents.schemas import (
    DocAnalysis,
    EvidenceAgentInput,
    EvidenceAnalysis,
    EvidenceLink,
    EvidenceLLMOutput,
    Inconsistency,
    WarrantyDetail,
)
from app.agents.tools import extractors as ex

PROOF_OF_PURCHASE = {"invoice", "receipt", "order_confirmation", "payment_record"}
COMMUNICATION = {"email", "screenshot", "communication"}

# What a reader would expect to see for each kind of complaint (deterministic checklist).
_EXPECTED = {
    "defective_product": [("a photo or video showing the defect", {"screenshot", "other"})],
    "refund_denied": [("the company's message refusing the refund", COMMUNICATION)],
    "return_refused": [("the company's message refusing the return", COMMUNICATION)],
    "warranty_rejected": [("the warranty card or terms", {"warranty"}),
                          ("the warranty rejection message", COMMUNICATION)],
    "delayed_delivery": [("the order confirmation showing the promised delivery date",
                          {"order_confirmation"})],
    "unfair_cancellation": [("the booking confirmation", {"order_confirmation"}),
                            ("proof of when you cancelled", COMMUNICATION)],
    "incorrect_billing": [("statements showing the disputed charges", {"payment_record", "invoice"})],
    "subscription_dispute": [("statements showing the charges after cancellation",
                              {"payment_record", "invoice"}),
                             ("proof of cancellation", COMMUNICATION)],
    "unresponsive_support": [("the support tickets or messages that went unanswered", COMMUNICATION)],
    "service_not_delivered": [("the booking or order confirmation", {"order_confirmation", "invoice"})],
}

_REFUSAL = ("unable", "cannot", "can't", "refus", "denied", "reject", "decline", "not eligible")


class EvidenceIntelligenceAgent(BaseAgent[EvidenceAgentInput, EvidenceAnalysis]):
    name = "evidence"
    title = "Evidence Intelligence Agent"
    responsibility = "Analyse uploaded evidence and connect it to the complaint without inventing facts."
    instructions = (
        "You receive facts that were extracted deterministically from the documents. Write a "
        "short factual summary of how strongly the evidence supports the complaint. Do not "
        "add any fact that is not in the extracted data."
    )
    tools = ["pdf_text_extraction", "ocr", "regex_field_extractors"]
    input_model = EvidenceAgentInput
    output_model = EvidenceAnalysis
    critical = False

    def run(self, inp: EvidenceAgentInput, ctx: AgentContext) -> EvidenceAnalysis:
        p = inp.profile
        docs: list[DocAnalysis] = []
        links: list[EvidenceLink] = []
        inconsistencies: list[Inconsistency] = []

        for d in inp.documents:
            text = d.extracted_text or ""
            ok = bool(text.strip()) and d.extraction_status == "completed"
            warranty = ex.extract_warranty(text) if ok else None
            docs.append(DocAnalysis(
                evidence_id=d.evidence_id, filename=d.filename, doc_type=d.category,
                companies=ex.extract_companies(text) if ok else [],
                dates=ex.extract_dates(text) if ok else [],
                amounts=ex.extract_amounts(text) if ok else [],
                order_ids=ex.extract_order_ids(text) if ok else [],
                warranty=WarrantyDetail(period_months=warranty[0], excerpt=warranty[1]) if warranty else None,
                key_statements=ex.key_statements(text) if ok else [],
                text_available=ok,
                simulated_extraction="SIMULATED OCR" in text,
            ))
            if not ok:
                inconsistencies.append(Inconsistency(
                    description=f"No readable text could be extracted from '{d.filename}'. "
                                "It cannot support the analysis until it is readable.",
                    severity="info", evidence_ids=[d.evidence_id]))

        links = self._links(p, docs)
        inconsistencies += self._inconsistencies(p, docs)
        missing = self._missing(p, inp)
        strength = self._strength(inp, docs, inconsistencies, missing)

        llm = ctx.llm.complete_structured(
            task="evidence", system=self.system_prompt(),
            prompt=f"Facts: documents={len(docs)}, links={len(links)}, missing={missing}, strength={strength}",
            schema=EvidenceLLMOutput,
            context={"doc_count": len(docs), "docs_with_text": sum(d.text_available for d in docs),
                     "links_count": len(links), "inconsistencies": len(inconsistencies),
                     "missing": missing, "strength": strength},
        )
        return EvidenceAnalysis(
            documents=docs, links=links, missing_evidence=missing,
            inconsistencies=inconsistencies, summary=llm.summary,
            overall_strength=strength,  # computed deterministically; the LLM only words the summary
            verification_status="simulated" if any(d.simulated_extraction for d in docs) else "ai_generated",
        )

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _links(p, docs: list[DocAnalysis]) -> list[EvidenceLink]:
        out: list[EvidenceLink] = []
        for d in docs:
            if not d.text_available:
                continue
            if p.amount is not None and p.amount in d.amounts:
                out.append(EvidenceLink(claim=f"Payment of Rs {p.amount:,.2f} is documented",
                                        evidence_id=d.evidence_id, filename=d.filename,
                                        excerpt=f"Amount Rs {p.amount:,.2f} appears in the document"))
            if p.order_reference and p.order_reference.upper() in d.order_ids:
                out.append(EvidenceLink(claim="The order reference matches the purchase documents",
                                        evidence_id=d.evidence_id, filename=d.filename,
                                        excerpt=f"Order ID {p.order_reference.upper()}"))
            if p.transaction_date and p.transaction_date.isoformat() in d.dates:
                out.append(EvidenceLink(claim="The transaction date is confirmed by the documents",
                                        evidence_id=d.evidence_id, filename=d.filename,
                                        excerpt=f"Date {p.transaction_date.isoformat()}"))
            if d.warranty:
                out.append(EvidenceLink(claim="Warranty terms are documented",
                                        evidence_id=d.evidence_id, filename=d.filename,
                                        excerpt=d.warranty.excerpt[:200]))
            for s in d.key_statements:
                low = s.lower()
                if ("refund" in low or "return" in low or "warranty" in low) and any(w in low for w in _REFUSAL):
                    out.append(EvidenceLink(claim="The company declined the request",
                                            evidence_id=d.evidence_id, filename=d.filename,
                                            excerpt=s[:240]))
                    break
        return out

    @staticmethod
    def _inconsistencies(p, docs: list[DocAnalysis]) -> list[Inconsistency]:
        out: list[Inconsistency] = []
        readable = [d for d in docs if d.text_available]
        money_docs = [d for d in readable if d.doc_type in PROOF_OF_PURCHASE and d.amounts]
        if p.amount is not None and money_docs and not any(p.amount in d.amounts for d in money_docs):
            seen = sorted({a for d in money_docs for a in d.amounts})
            out.append(Inconsistency(
                description=f"Your complaint states Rs {p.amount:,.2f}, but your purchase documents "
                            f"show: {', '.join(f'Rs {a:,.2f}' for a in seen)}. Please check which is correct.",
                severity="warning", evidence_ids=[d.evidence_id for d in money_docs]))
        named = [d for d in readable if d.companies]
        if p.company and named and not any(ex.names_match(p.company, c) for d in named for c in d.companies):
            out.append(Inconsistency(
                description=f"The company in your complaint ('{p.company}') does not appear in the "
                            "documents, which name a different seller. The seller or merchant of "
                            "record may differ from the brand you dealt with.",
                severity="warning", evidence_ids=[d.evidence_id for d in named]))
        ids = [d for d in readable if d.order_ids]
        if p.order_reference and ids and not any(p.order_reference.upper() in d.order_ids for d in ids):
            out.append(Inconsistency(
                description=f"The order reference '{p.order_reference}' is not found in the documents "
                            "that contain order IDs.",
                severity="warning", evidence_ids=[d.evidence_id for d in ids]))
        dated = [d for d in readable if d.dates and d.doc_type in PROOF_OF_PURCHASE]
        if p.transaction_date and dated and not any(p.transaction_date.isoformat() in d.dates for d in dated):
            out.append(Inconsistency(
                description=f"Your stated transaction date ({p.transaction_date.isoformat()}) does not "
                            "match any date in your purchase documents.",
                severity="info", evidence_ids=[d.evidence_id for d in dated]))
        return out

    @staticmethod
    def _missing(p, inp: EvidenceAgentInput) -> list[str]:
        cats = {d.category for d in inp.documents}
        missing: list[str] = []
        if not cats & PROOF_OF_PURCHASE:
            missing.append("proof of purchase (invoice, receipt, order confirmation or payment record)")
        for label, acceptable in _EXPECTED.get(p.category, []):
            if not cats & acceptable:
                missing.append(label)
        return missing

    @staticmethod
    def _strength(inp, docs, inconsistencies, missing) -> str:
        if not inp.documents:
            return "none"
        readable = [d for d in docs if d.text_available]
        has_proof = any(d.doc_type in PROOF_OF_PURCHASE for d in readable)
        warnings = [i for i in inconsistencies if i.severity in ("warning", "critical")]
        if not has_proof or not readable:
            return "low"
        if missing or warnings:
            return "medium"
        return "high"

    def fallback(self, error: str) -> EvidenceAnalysis:
        return EvidenceAnalysis(
            summary=f"Evidence analysis could not be completed ({error}). Continuing without it.",
            overall_strength="none",
            inconsistencies=[Inconsistency(description="Evidence analysis failed; results are incomplete.",
                                           severity="warning")],
        )
