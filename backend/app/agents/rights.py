from app.agents.base import AgentContext, BaseAgent
from app.agents.schemas import (
    ConsumerRightsResearch,
    RightFinding,
    RightsAgentInput,
    RightsLLMOutput,
    SourceRef,
)
from app.agents.tools.knowledge import KnowledgeBase
from app.core.config import get_settings
from app.rag.retrieve import Retriever, build_context, verification_age_days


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
        if not ctx.embeddings.is_simulated:
            return self._run_rag(inp, ctx)  # real mode: ingested official documents only, never the demo table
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

    # ------------------------------------------------------------------ real mode (RAG)
    def _run_rag(self, inp: RightsAgentInput, ctx: AgentContext) -> ConsumerRightsResearch:
        cfg, p = get_settings(), inp.profile
        retriever = Retriever(ctx.embeddings, ctx.vector_store, collection=cfg.rag_collection,
                              rerank=cfg.rag_rerank, rerank_weight=cfg.rag_rerank_weight)
        passages = retriever.search(
            f"{p.category.replace('_', ' ')} {p.summary}", categories=[p.category],
            jurisdiction=cfg.rag_jurisdiction or None, is_ecommerce=p.is_ecommerce,
            top_k=cfg.rag_top_k, min_score=cfg.rag_min_score)
        if not passages:
            return ConsumerRightsResearch(
                uncertainties=["No legal documents matched. Either the legal knowledge base has not been loaded "
                               "(see knowledge/README.md) or nothing relevant was found. No legal provisions are "
                               "suggested; check the official texts manually."],
                verification_status="needs_verification")
        context, used = build_context(passages)
        by_id = {x.chunk_id: x for x in used}
        llm = ctx.llm.complete_structured(
            task="rights", system=self.system_prompt(),
            prompt="Candidate passages (verbatim from official documents):\n" + "\n".join(
                f"- {x.chunk_id}: {x.citation}: {x.text[:900]}" for x in used) + f"\n\nComplaint: {p.summary}",
            schema=RightsLLMOutput,
            context={"category": p.category, "company": p.company,
                     "candidates": [{"kb_id": x.chunk_id, "title": x.title, "provision": x.citation,
                                     "summary": x.text[:300]} for x in used], "rag_context": context})
        findings: list[RightFinding] = []
        seen: set[str] = set()
        for item in llm.items:
            x = by_id.get(item.kb_id)
            if x is None or x.chunk_id in seen:  # an id we did not retrieve is dropped, never "repaired"
                continue
            seen.add(x.chunk_id)
            notes: list[str] = []
            age = verification_age_days(x, ctx.today)
            fresh = age <= cfg.rag_max_verification_age_days
            if not fresh:
                notes.append(f"This document was last verified {age} days ago. Re-verify it against the official text.")
            if x.authority != "official":
                notes.append("This is not an official publication of the issuing body. Verify against the official text.")
            if x.publication_date is None:
                notes.append("The document's publication date was not recorded; check it is the current version.")
            status = "verified_source" if (x.authority == "official" and fresh) else "needs_verification"
            conf = round(min(1.0, max(0.0, x.score)), 2)
            findings.append(RightFinding(
                concept=x.section_ref or x.title, provision=x.citation, instrument=x.instrument,
                why_it_may_apply=item.why_it_may_apply, limitations=item.limitations,
                source=SourceRef(title=x.citation, url=x.source_url, source_type="legal",
                                 verification_status=status, confidence=conf,
                                 source_class="official" if x.authority == "official" else "secondary",
                                 published=x.publication_date.isoformat() if x.publication_date else None,
                                 excerpt=x.text),
                verification_status=status, confidence=conf, kb_id=x.chunk_id, excerpt=x.text,
                section_ref=x.section_ref, page=x.page, last_verified=x.last_verified_date.isoformat(),
                notes=notes))
        uncertainties = list(llm.uncertainties)
        if not findings:
            uncertainties.append("Passages were retrieved but none was selected as relevant. No legal provisions "
                                 "are suggested.")
        uncertainties.append("Whether a provision applies depends on facts that only a Commission can decide. "
                             "This is not legal advice.")
        return ConsumerRightsResearch(
            findings=findings, uncertainties=list(dict.fromkeys(uncertainties)),
            verification_status="verified_source" if findings and all(
                f.verification_status == "verified_source" for f in findings) else "needs_verification")

    def fallback(self, error: str) -> ConsumerRightsResearch:
        return ConsumerRightsResearch(
            uncertainties=[f"Consumer-rights research failed ({error}). Do not rely on any legal "
                           "references until this is re-run or checked manually."],
            verification_status="needs_verification",
        )
