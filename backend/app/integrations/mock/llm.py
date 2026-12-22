"""Deterministic mock LLM.

Produces realistic *structured* output derived from the structured ``context`` the agent passes
in (never random text). It is explicitly simulated: ``is_simulated = True`` propagates into
every investigation so the UI can label results.
"""

import re
from collections import defaultdict
from typing import Any

from app.integrations.base import LLMProvider, T, ToolCallLog, ToolHandler, ToolSpec
from app.integrations.usage import ProviderCall, record

CATEGORY_LABELS = {
    "defective_product": "a defective product",
    "refund_denied": "a refused refund",
    "delayed_delivery": "a delayed delivery",
    "warranty_rejected": "a rejected warranty claim",
    "unfair_cancellation": "unfair cancellation charges",
    "incorrect_billing": "incorrect billing",
    "subscription_dispute": "a subscription billing dispute",
    "service_not_delivered": "a service that was not delivered",
    "unresponsive_support": "unresponsive customer support",
    "return_refused": "a refused return",
    "other": "a consumer grievance",
}

_CATEGORY_HINTS = [
    ("warranty", "warranty_rejected"),
    ("subscription", "subscription_dispute"),
    ("renew", "subscription_dispute"),
    ("cancel", "unfair_cancellation"),
    ("not delivered", "delayed_delivery"),
    ("delay", "delayed_delivery"),
    ("not received", "delayed_delivery"),
    ("overcharg", "incorrect_billing"),
    ("billed", "incorrect_billing"),
    ("refund", "refund_denied"),
    ("return", "return_refused"),
    ("defect", "defective_product"),
    ("not working", "defective_product"),
    ("broken", "defective_product"),
    ("no response", "unresponsive_support"),
]
_ECOM_HINTS = (
    "order", "online", "website", "app ", "delivery", "marketplace", "amazon", "flipkart",
    "myntra", "swiggy", "zomato", "cart", "courier",
)

_FOLLOW_UPS = {
    "defective_product": ["When did you first notice the defect?", "Did you report it to the company with photos or video?"],
    "refund_denied": ["What reason did the company give for refusing the refund?", "Was the refund request made within the stated return window?"],
    "delayed_delivery": ["What delivery date was promised at the time of purchase?", "Did you receive any tracking updates or delay notices?"],
    "warranty_rejected": ["What reason did the service centre give for rejecting the claim?", "Do you have the warranty card and purchase invoice?"],
    "unfair_cancellation": ["What cancellation charge was applied and on what basis?", "When did you cancel and was this within the free-cancellation window?"],
    "incorrect_billing": ["Which charges do you believe are incorrect?", "Do you have the statements showing the disputed amounts?"],
    "subscription_dispute": ["When did you cancel the subscription?", "Were you charged after the cancellation date?"],
}

_RIGHTS_WHY = {
    "cpa-2-9": "Your complaint is about {issue}. The consumer rights described here (such as the right to be informed and the right to seek redressal) are the general framework under which a consumer can raise this kind of grievance.",
    "cpa-2-10": "You describe {issue}. The Act's definition of a 'defect' may be relevant to whether the goods fell short of the expected standard of quality.",
    "cpa-2-11": "You describe {issue} involving {company}. The definition of 'deficiency' in service may be relevant if the service fell short of what was promised or paid for.",
    "cpa-2-46": "The dispute involves {issue}. If the charges or terms you were subjected to are one-sided, the concept of an 'unfair contract' may be relevant.",
    "cpa-2-47": "You describe {issue} with {company}. Refusing to refund or take back goods or services in certain circumstances is the kind of conduct the concept of an 'unfair trade practice' addresses.",
    "cpa-ch6": "If the product caused harm or is unsafe, the product liability chapter may be relevant. It is likely less relevant if the issue is only a refund or delay.",
    "cpa-34": "This explains where a complaint may eventually be filed if the matter is not resolved through the company or the helpline.",
    "cpa-35": "This describes how a complaint is filed with the Commission, which becomes relevant only if you escalate beyond the company and the helpline.",
    "cpa-69": "A limitation period applies to filing before a Commission. Based on the transaction date you gave, you should check how much time remains.",
    "jur-2021": "The amount you paid determines which Commission would hear a formal case, if you escalate.",
    "ecom-4": "{company} appears to operate online. E-commerce rules require marketplace platforms to maintain a grievance mechanism, which you can use before escalating.",
    "ecom-5": "If {company} sold the goods through an online marketplace, the duties of sellers on such platforms (including regarding refunds and returns) may be relevant.",
    "nch-guidance": "The National Consumer Helpline is a pre-litigation channel you can use if the company does not resolve the matter.",
    "ejagriti-guidance": "e-Jagriti is the portal for formal consumer commission cases and is the later escalation step if pre-litigation routes fail.",
}
_RIGHTS_LIMIT = (
    "This is a pointer, not legal advice. Whether it applies depends on the facts and on the "
    "Commission's interpretation. Verify against the official text before relying on it."
)

_POLICY_TYPES = [
    ("refund", "refund"), ("return", "return"), ("cancel", "cancellation"),
    ("warranty", "warranty"), ("subscription", "cancellation"),
    ("terms", "terms"), ("support", "support"), ("grievance", "support"),
]


def _nice_date(iso: str) -> str:
    from datetime import date as _d
    try:
        return _d.fromisoformat(str(iso)).strftime("%d %B %Y")
    except ValueError:
        return str(iso)


def _fmt_money(v: Any) -> str:
    try:
        return f"Rs {float(v):,.2f}"
    except (TypeError, ValueError):
        return ""


class MockLLMProvider(LLMProvider):
    name = "mock-llm"
    is_simulated = True

    def __init__(self, fail_first: dict[str, int] | None = None) -> None:
        # Test hook: make a task fail N times before succeeding (to exercise retries).
        self._fail_first = dict(fail_first or {})
        self.calls: dict[str, int] = defaultdict(int)

    def complete_structured(
        self, *, task: str, system: str, prompt: str, schema: type[T],
        context: dict[str, Any] | None = None,
    ) -> T:
        self.calls[task] += 1
        # Calls are counted, but tokens stay 0 and cost unknown: a simulation must not invent usage figures.
        if self._fail_first.get(task, 0) > 0:
            self._fail_first[task] -= 1
            record(ProviderCall("llm", task, self.name, "mock", ok=False, error_type="RuntimeError"))
            raise RuntimeError(f"simulated transient LLM failure for task '{task}'")
        handler = getattr(self, f"_task_{task}", None)
        if handler is None:
            raise NotImplementedError(f"MockLLMProvider has no handler for task '{task}'")
        out = schema.model_validate(handler(context or {}))
        record(ProviderCall("llm", task, self.name, "mock"))
        return out

    def complete_with_tools(
        self, *, task: str, system: str, prompt: str, tools: list[ToolSpec], handler: ToolHandler,
        schema: type[T], max_tool_calls: int = 3, context: dict[str, Any] | None = None,
    ) -> tuple[T, list[ToolCallLog]]:
        """Deterministic stand-in: calls ``web_search`` for each candidate query the agent supplied, then answers."""
        self.calls[task] += 1
        if self._fail_first.get(task, 0) > 0:
            self._fail_first[task] -= 1
            record(ProviderCall("llm", task, self.name, "mock", ok=False, error_type="RuntimeError"))
            raise RuntimeError(f"simulated transient LLM failure for task '{task}'")
        log: list[ToolCallLog] = []
        for q in (context or {}).get("candidate_queries", [])[:max(0, max_tool_calls)]:
            try:
                handler("web_search", {"query": q})
                ok = True
            except Exception:  # noqa: BLE001 - same contract as the real loop: a failing tool does not stop the answer
                ok = False
            log.append(ToolCallLog(name="web_search", arguments={"query": q}, ok=ok))
        out = schema.model_validate({"rationale": "[SIMULATED] extra searches proposed from the complaint category",
                                     "queries_run": [c.arguments["query"] for c in log]})
        record(ProviderCall("llm", task, self.name, "mock"))
        return out, log

    # ---------------------------------------------------------------- intake
    def _task_intake(self, ctx: dict) -> dict:
        f = ctx["facts"]
        text = f"{f['title']} {f['description']}".lower()
        category = f.get("category") or "other"
        if category == "other":
            category = next((c for k, c in _CATEGORY_HINTS if k in text), "other")
        is_ecom = any(k in text for k in _ECOM_HINTS) or bool(f.get("order_reference"))
        issue = CATEGORY_LABELS.get(category, CATEGORY_LABELS["other"])
        parts = []
        if f.get("transaction_date"):
            what = f.get("product_or_service") or "a product/service"
            amt = f" for {_fmt_money(f['transaction_amount'])}" if f.get("transaction_amount") else ""
            ref = f" (order/reference {f['order_reference']})" if f.get("order_reference") else ""
            parts.append(f"{_nice_date(f['transaction_date'])}: Transaction with {f['company_name']} - {what}{amt}{ref}.")
        parts.append(f"Issue: {f['title'].strip().rstrip('.')}.")
        if f.get("prior_contact_date"):
            parts.append(f"{_nice_date(f['prior_contact_date'])}: Complaint raised with the company; the matter remains unresolved.")
        summary = (
            f"Complaint against {f['company_name']} concerning {issue}. "
            f"{f['description'].strip()[:280]}"
        )
        return {
            "summary": summary,
            "category": category,
            "chronology": parts,
            "is_ecommerce": is_ecom,
            "follow_up_questions": _FOLLOW_UPS.get(category, ["Is there anything else the company told you about this issue?"]),
        }

    # -------------------------------------------------------------- evidence
    def _task_evidence(self, ctx: dict) -> dict:
        n, with_text, strength = ctx["doc_count"], ctx["docs_with_text"], ctx["strength"]
        if n == 0:
            summary = "No evidence has been uploaded yet. The complaint currently rests only on your description."
        else:
            summary = (
                f"{with_text} of {n} uploaded document(s) yielded readable text. "
                f"{ctx.get('links_count', 0)} statement(s) link directly to your complaint. "
            )
            if ctx.get("inconsistencies"):
                summary += f"{ctx['inconsistencies']} inconsistency(ies) need your attention. "
            if ctx.get("missing"):
                summary += "Missing evidence: " + "; ".join(ctx["missing"]) + "."
        return {"summary": summary.strip(), "overall_strength": strength}

    # ---------------------------------------------------------------- policy
    def _task_policy(self, ctx: dict) -> dict:
        items = []
        for r in ctx["results"]:
            title = r["title"].lower()
            ptype = next((t for k, t in _POLICY_TYPES if k in title), "terms")
            content = r["content"]
            body = content.split(". ", 1)[1] if ". " in content else content
            excerpt = body[:260].rstrip()
            items.append({
                "result_index": r["index"],
                "policy_type": ptype,
                "relevant": True,
                "summary": f"Describes the company's {ptype} terms as retrieved from the source.",
                "clause_excerpt": excerpt,
            })
        return {"items": items, "conflicts_or_outdated": []}

    # ---------------------------------------------------------------- rights
    def _task_rights(self, ctx: dict) -> dict:
        issue = CATEGORY_LABELS.get(ctx.get("category", "other"), CATEGORY_LABELS["other"])
        company = ctx.get("company") or "the company"
        items = [
            {
                "kb_id": c["kb_id"],
                "why_it_may_apply": _RIGHTS_WHY.get(c["kb_id"], "May be relevant to your grievance.").format(issue=issue, company=company),
                "limitations": _RIGHTS_LIMIT,
            }
            for c in ctx["candidates"]
        ]
        return {
            "items": items,
            "uncertainties": [
                "All provisions are listed as potentially relevant and are unverified against the official text.",
                "Whether a provision applies depends on facts that only a Commission can decide.",
            ],
        }

    # ----------------------------------------------------------- eligibility
    def _task_eligibility(self, ctx: dict) -> dict:
        label = ctx["channel_label"]
        reasons = " ".join(ctx["reasons"])
        text = (
            f"Recommended next step: {label}. {reasons} "
            "This recommendation comes from fixed escalation rules; this text only explains it. "
            "Time limits mentioned are guidelines or statutory figures that you should verify."
        )
        return {"explanation": text}

    # ---------------------------------------------------------------- draft
    # ------------------------------------------------------------ supervisor briefing
    def _task_briefing(self, ctx: dict) -> dict:
        issue = CATEGORY_LABELS.get(ctx.get("category") or "other", CATEGORY_LABELS["other"])
        channel = {"company_support": "the company's own support", "nch": "the National Consumer Helpline",
                   "e_jagriti": "the consumer commission (e-Jagriti)"}.get(ctx.get("recommended_channel"), "the next step")
        strengths = []
        if ctx.get("evidence_documents"):
            strengths.append(f"{ctx['evidence_documents']} evidence document(s) were read and checked against your details.")
        if ctx.get("policy_findings"):
            strengths.append(f"{ctx['policy_findings']} company policy finding(s) were found.")
        check = [i["message"] for i in ctx.get("issues", []) if i["severity"] in ("critical", "warning")][:4]
        if ctx.get("rights_need_verification"):
            check.append("Legal pointers are not verified. Check them against the official text before relying on them.")
        if ctx.get("simulated"):
            check.append("This run used SIMULATED data, so nothing here is real research.")
        return {
            "headline": f"Your complaint against {ctx.get('company') or 'the company'} about {issue} is ready for review.",
            "strengths": strengths[:4], "double_check": check[:6],
            "next_step": f"Read the draft, then approve it to prepare guidance for {channel}. Nothing is filed for you.",
        }

    def _task_draft(self, ctx: dict) -> dict:
        f = ctx["facts"]
        bits = []
        when = f" on {_nice_date(f['transaction_date'])}" if f.get("transaction_date") else ""
        what = f.get("product_or_service") or "the product/service"
        amt = f" for {_fmt_money(f['transaction_amount'])}" if f.get("transaction_amount") else ""
        ref = f" (order/reference: {f['order_reference']})" if f.get("order_reference") else ""
        bits.append(f"I am writing to raise a complaint regarding {what} purchased from {f['company_name']}{when}{amt}{ref}.")
        bits.append(re.sub(r"\s+", " ", f["description"].strip()))
        if f.get("prior_contact_date"):
            # Letters to the company address its team; letters to NCH or a commission refer to "the company".
            who = "your team" if ctx.get("draft_type", "company_complaint") in ("company_complaint", "escalation_letter", "follow_up") else "the company"
            bits.append(f"I first contacted {who} on {_nice_date(f['prior_contact_date'])}, but the matter has not been resolved.")
        resolution = (f.get("desired_resolution") or "an appropriate resolution").strip()
        first = resolution.split(" ", 1)[0]
        if first[:1].isupper() and not first.isupper():  # keep acronyms (e.g. "UPI refund") intact
            resolution = resolution[0].lower() + resolution[1:]
        req = f"I request {resolution.strip().rstrip('.')}. I would appreciate a written response and resolution within 15 days of this complaint."
        if ctx.get("revision_note"):
            req += f" (Revision note from user: {ctx['revision_note']})"
        return {"issue_narrative": "\n\n".join(bits), "resolution_request": req}
