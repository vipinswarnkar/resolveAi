import re
from datetime import datetime, timezone

from app.agents.base import AgentContext, BaseAgent
from app.agents.schemas import (
    PolicyAgentInput,
    ResearchPlan,
    PolicyFinding,
    PolicyLLMOutput,
    PolicyResearch,
    SourceRef,
)
from app.core.config import get_settings
from app.core.errors import ProviderError
from app.integrations import sourcing
from app.integrations.base import ToolSpec

# Which policy documents to look for, by complaint category.
_QUERIES = {
    "defective_product": ["refund policy", "return policy", "warranty terms"],
    "refund_denied": ["refund policy", "return policy"],
    "return_refused": ["return policy", "refund policy"],
    "warranty_rejected": ["warranty terms", "terms of service"],
    "delayed_delivery": ["cancellation policy", "terms of service"],
    "unfair_cancellation": ["cancellation policy", "refund policy"],
    "incorrect_billing": ["terms of service", "customer support grievance"],
    "subscription_dispute": ["subscription cancellation policy", "refund policy"],
    "service_not_delivered": ["terms of service", "cancellation policy"],
    "unresponsive_support": ["customer support grievance redressal", "terms of service"],
    "other": ["terms of service", "customer support grievance"],
}


def _norm(s: str) -> str:
    return re.sub(r"\W+", " ", s.lower()).strip()


def _day_counts(text: str) -> set[str]:
    return set(re.findall(r"(\d+)\s*(?:business\s*)?days?", text.lower()))


_PLAN_SYSTEM = (
    "You help research a company's consumer policies for an Indian consumer complaint. Use web_search to find policy "
    "documents the standard searches may have missed (grievance redressal, return/refund/cancellation terms, "
    "warranty). Search only for the named company's own policies. Do not search for personal data about anyone. "
    "Finish by calling submit_result with a one-sentence rationale and the queries you ran."
)
_SEARCH_TOOL = ToolSpec(
    name="web_search",
    description="Search the web. Returns up to 5 results as 'title | site | snippet'. Use specific queries.",
    parameters={"type": "object", "properties": {"query": {"type": "string", "minLength": 3, "maxLength": 200}},
                "required": ["query"], "additionalProperties": False},
)


class PolicyResearchAgent(BaseAgent[PolicyAgentInput, PolicyResearch]):
    name = "policy"
    title = "Policy Research Agent"
    responsibility = "Find and extract the company's refund, return, cancellation and warranty terms."
    instructions = (
        "For each search result decide which policy type it describes and extract the single most "
        "relevant clause. clause_excerpt MUST be copied verbatim from the result content. "
        "Flag results that conflict with each other or look outdated."
    )
    tools = ["search_provider"]
    input_model = PolicyAgentInput
    output_model = PolicyResearch
    critical = False

    def _extra_searches(self, inp, ctx, company, baseline, raw, warnings) -> list[str]:
        """Optional: let the model propose a few more searches. Anything it finds goes through the same source
        classification and verbatim-excerpt grounding as the baseline results, so it can add sources, not claims."""
        cfg = get_settings()
        if not cfg.policy_agent_tools or cfg.policy_max_extra_searches < 1:
            return []
        executed: list[str] = []
        seen = {q.lower() for q in baseline}

        def handler(name: str, args: dict) -> str:
            if name != "web_search":
                return "Unknown tool."
            q = " ".join(str(args.get("query", "")).split())
            if not 3 <= len(q) <= 200:
                return "Invalid query."
            if q.lower() in seen:
                return "That query was already run."
            if len(executed) >= cfg.policy_max_extra_searches:
                return "Search budget used up. Call submit_result now."
            seen.add(q.lower())
            executed.append(q)
            try:
                found = ctx.search.search(q, company=company, max_results=3)
            except ProviderError as exc:
                warnings.append(f"Extra search '{q}' failed: {getattr(exc, 'message', exc)}")
                return "The search failed."
            raw.extend(found)
            return "\n".join(f"{i}. {r.title[:120]} | {sourcing.host_of(r.url)} | {r.snippet[:160]}"
                             for i, r in enumerate(found[:5], 1)) or "No results."

        prompt = (f"Company: {company}\nComplaint category: {inp.profile.category}\n"
                  f"Searches already run: {baseline}\n"
                  f"Titles found so far: {[r.title[:80] for r in raw[:8]]}\n"
                  "Propose and run only the extra searches that would add something.")
        candidates = [f"{company} grievance redressal officer", f"{company} terms of use"]
        try:
            ctx.llm.complete_with_tools(
                task="policy_research_plan", system=_PLAN_SYSTEM, prompt=prompt, tools=[_SEARCH_TOOL], handler=handler,
                schema=ResearchPlan, max_tool_calls=cfg.policy_max_extra_searches,
                context={"candidate_queries": candidates})
        except (ProviderError, NotImplementedError, RuntimeError) as exc:
            warnings.append(f"Extra research planning was skipped: {getattr(exc, 'message', None) or type(exc).__name__}")
        return executed

    def run(self, inp: PolicyAgentInput, ctx: AgentContext) -> PolicyResearch:
        company = inp.profile.company or ""
        queries = [f"{company} {q}".strip() for q in _QUERIES.get(inp.profile.category, _QUERIES["other"])]

        cfg = get_settings()
        raw, warnings, failures = [], [], []
        for q in queries:
            try:
                raw.extend(ctx.search.search(q, company=company, max_results=3))
            except ProviderError as exc:
                failures.append(exc)
                warnings.append(f"Search for '{q}' failed: {exc.message if hasattr(exc, 'message') else exc}")
        if failures and len(failures) == len(queries):
            # Every search failed: say so. Never answer from mock data or from memory in real mode.
            raise failures[-1]
        queries = queries + self._extra_searches(inp, ctx, company, queries, raw, warnings)
        results, notes = sourcing.prepare(
            raw, company, official=sourcing.csv_domains(cfg.search_official_domains),
            preferred=sourcing.csv_domains(cfg.search_preferred_domains),
            blocked=sourcing.csv_domains(cfg.search_blocked_domains), max_age_days=cfg.search_max_age_days)
        warnings += notes
        results = results[:6]

        if not results:
            return PolicyResearch(
                queries=queries, is_simulated=ctx.search.is_simulated, warnings=warnings,
                conflicts_or_outdated=["No policy documents were found for this company. "
                                       "Check the company's website directly."],
                verification_status="needs_verification",
            )

        llm = ctx.llm.complete_structured(
            task="policy", system=self.system_prompt(),
            prompt="Search results:\n" + "\n".join(
                f"[{i}] {r.title}\n{r.content[:1500]}" for i, r in enumerate(results)),
            schema=PolicyLLMOutput,
            context={"company": company, "results": [
                {"index": i, "title": r.title, "snippet": r.snippet, "content": r.content}
                for i, r in enumerate(results)]},
        )

        findings: list[PolicyFinding] = []
        outdated: list[str] = []
        now = datetime.now(timezone.utc)
        for item in llm.items:
            if not (0 <= item.result_index < len(results)) or not item.relevant:
                continue
            r = results[item.result_index]  # the URL always comes from the retrieved result, never from the model
            notes: list[str] = []
            excerpt = item.clause_excerpt.strip()
            # Anti-hallucination guard: a quoted clause must really exist in the source text.
            matched = bool(excerpt) and _norm(excerpt) in _norm(r.content)
            if not matched:
                excerpt = r.snippet or r.content[:240]
                notes.append("The extracted clause could not be matched to the source; "
                             "showing the source snippet instead.")
            published = sourcing.parse_published(r.published)
            stale = sourcing.is_stale(published, now, cfg.search_max_age_days)
            if not r.published:
                notes.append("No publication date available; confirm this version applied on your "
                             "transaction date.")
            elif published is None:
                notes.append(f"Publication date '{r.published}' could not be read; confirm the version.")
            if stale:
                outdated.append(f"'{r.title}' was published {r.published}, which may be out of date.")
                notes.append("This page may be outdated. Check the company's current policy.")
            if r.source_class == "secondary":
                notes.append("Not from the company's or a government site: treat as secondary and verify.")
            elif r.source_class == "company_site":
                notes.append("The domain matches the company name; confirm it is the company's own site.")
            # 'verified_source' = the quoted text is verbatim in a retrieved official/company page and not stale.
            if ctx.search.is_simulated:
                status = "simulated"
            elif matched and not stale and r.source_class in ("official", "company_site"):
                status = "verified_source"
            else:
                status = "needs_verification"
            findings.append(PolicyFinding(
                policy_type=item.policy_type, title=r.title, clause_excerpt=excerpt[:600],
                summary=item.summary,
                source=SourceRef(title=r.title, url=r.url, source_type="policy",
                                 retrieved_at=r.retrieved_at, verification_status=status,
                                 confidence=r.confidence, source_class=r.source_class,
                                 published=r.published, excerpt=excerpt[:600]),
                confidence=r.confidence, notes=notes,
            ))

        conflicts = list(llm.conflicts_or_outdated) + outdated + self._conflicts(findings)
        status = ("simulated" if ctx.search.is_simulated else
                  "verified_source" if findings and all(f.source.verification_status == "verified_source"
                                                        for f in findings) else "needs_verification")
        return PolicyResearch(
            findings=findings, conflicts_or_outdated=conflicts, queries=queries,
            sources=[f.source for f in findings], is_simulated=ctx.search.is_simulated,
            verification_status=status, warnings=warnings,
        )

    @staticmethod
    def _conflicts(findings: list[PolicyFinding]) -> list[str]:
        out: list[str] = []
        by_type: dict[str, list[PolicyFinding]] = {}
        for f in findings:
            by_type.setdefault(f.policy_type, []).append(f)
        for t, items in by_type.items():
            if len(items) < 2:
                continue
            counts = [_day_counts(i.clause_excerpt) for i in items]
            if all(counts) and len({frozenset(c) for c in counts}) > 1:
                out.append(f"Sources disagree on time limits in the {t} policy; confirm which applies.")
        if findings and all(not f.source.retrieved_at for f in findings):
            out.append("Retrieval dates are missing for these sources.")
        return out

    def fallback(self, error: str) -> PolicyResearch:
        return PolicyResearch(
            conflicts_or_outdated=[f"Policy research failed ({error}). Check the company's "
                                   "policies manually before sending your complaint."],
            verification_status="needs_verification",
        )
