from app.agents.base import AgentContext, BaseAgent
from app.agents.schemas import (
    ConsumerRightsResearch,
    RightFinding,
    RightsAgentInput,
    RightsLLMOutput,
    SourceRef,
)
from app.agents.tools.knowledge import KnowledgeBase


class ConsumerRightsAgent(BaseAgent[RightsAgentInput, ConsumerRightsResearch]):
    name = "rights"
    title = "Consumer Rights Research Agent"
    responsibility = "Identify potentially relevant Indian consumer-protection provisions from the knowledge base."
    instructions = (
        "You are given candidate provisions retrieved from a curated knowledge base. For each, "
        "explain in plain language why it MAY apply to this complaint and what its limitations "
        "are. Use only the provided kb_id values; never cite any other section, rule or case. "
        "You are not a lawyer; never state a legal conclusion."
    )
    tools = ["knowledge_base_retrieval", "embedding_provider", "vector_store"]
    input_model = RightsAgentInput
    output_model = ConsumerRightsResearch
    critical = False

    def run(self, inp: RightsAgentInput, ctx: AgentContext) -> ConsumerRightsResearch:
        p = inp.profile
        kb = KnowledgeBase(ctx.embeddings, ctx.vector_store)
        query = f"{p.category.replace('_', ' ')} {p.summary}"
        candidates = kb.search(query, category=p.category, is_ecommerce=p.is_ecommerce, top_k=7)

        if not candidates:
            return ConsumerRightsResearch(
                uncertainties=["No matching provisions were found in the knowledge base. "
                               "Verification against the official texts is required."],
                verification_status="needs_verification",
            )

        by_id = {e.id: (e, score) for e, score in candidates}
        llm = ctx.llm.complete_structured(
            task="rights", system=self.system_prompt(),
            prompt="Candidate provisions:\n" + "\n".join(
                f"- {e.id}: {e.label} - {e.title}: {e.summary}" for e, _ in candidates)
            + f"\n\nComplaint: {p.summary}",
            schema=RightsLLMOutput,
            context={"category": p.category, "company": p.company,
                     "candidates": [{"kb_id": e.id, "title": e.title, "provision": e.label,
                                     "summary": e.summary} for e, _ in candidates]},
        )

        findings: list[RightFinding] = []
        for item in llm.items:
            hit = by_id.get(item.kb_id)
            if hit is None:  # the model tried to cite something we did not retrieve: drop it
                continue
            entry, score = hit
            status = "verified_source" if entry.verified else "needs_verification"
            findings.append(RightFinding(
                concept=entry.concepts[0] if entry.concepts else entry.title,
                provision=entry.label, instrument=entry.instrument,
                why_it_may_apply=item.why_it_may_apply, limitations=item.limitations,
                source=SourceRef(title=entry.label, url=entry.url,
                                 source_type="portal" if entry.source_type == "portal" else "legal",
                                 verification_status=status, confidence=min(0.8, max(0.2, score))),
                verification_status=status, confidence=round(min(0.8, max(0.2, score)), 2),
                kb_id=entry.id,
            ))

        uncertainties = list(llm.uncertainties)
        if any(f.verification_status == "needs_verification" for f in findings):
            uncertainties.append("Provisions marked 'needs verification' have not been checked "
                                 "against the official text by a person.")
        return ConsumerRightsResearch(
            findings=findings, uncertainties=list(dict.fromkeys(uncertainties)),
            verification_status="needs_verification",
        )

    def fallback(self, error: str) -> ConsumerRightsResearch:
        return ConsumerRightsResearch(
            uncertainties=[f"Consumer-rights research failed ({error}). Do not rely on any legal "
                           "references until this is re-run or checked manually."],
            verification_status="needs_verification",
        )
