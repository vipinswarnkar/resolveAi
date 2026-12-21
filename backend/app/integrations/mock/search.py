from datetime import datetime, timezone

from app.integrations.base import SearchProvider, SearchResult

_POLICIES = {
    "refund": (
        "Refund Policy",
        "Refunds are initiated after the returned item passes a quality check and are credited "
        "to the original payment method within 7-10 business days. Refund requests must be "
        "raised within 30 days of delivery. Shipping fees are non-refundable unless the item "
        "was defective or not as described.",
    ),
    "return": (
        "Returns Policy",
        "Products can be returned within 10 days of delivery if they are defective, damaged or "
        "not as described. Items must be unused and in original packaging with all accessories. "
        "A pickup will be arranged after a return request is approved.",
    ),
    "cancellation": (
        "Cancellation Policy",
        "Orders can be cancelled free of charge before dispatch. After dispatch, a cancellation "
        "fee of up to 5% of the order value may apply. Bookings cancelled less than 48 hours "
        "before the service date may be charged the first night / first billing period.",
    ),
    "warranty": (
        "Warranty Terms",
        "Products carry a 12-month manufacturer warranty against manufacturing defects from the "
        "date of purchase. Physical damage, liquid damage and unauthorised repairs are not "
        "covered. A valid invoice is required for warranty service.",
    ),
    "subscription": (
        "Subscription Terms",
        "Subscriptions renew automatically at the end of each billing period unless cancelled at "
        "least 24 hours before renewal. Charges for a period already started are not refunded. "
        "You can cancel anytime from the account settings page.",
    ),
    "terms": (
        "Terms of Service",
        "By using the service you agree to these terms. Disputes should first be raised with "
        "customer support. The company's grievance officer will acknowledge complaints within "
        "48 hours and aim to resolve them within one month.",
    ),
    "support": (
        "Customer Support and Grievance Redressal",
        "Contact customer support through the app or email. Unresolved complaints can be "
        "escalated to the grievance officer, who will acknowledge the complaint and respond "
        "within the stated timelines.",
    ),
}


def _slug(company: str) -> str:
    return "".join(c.lower() if c.isalnum() else "-" for c in company).strip("-") or "company"


class MockSearchProvider(SearchProvider):
    name = "mock-search"
    is_simulated = True

    def search(self, query: str, *, company: str | None = None, max_results: int = 5):
        q = query.lower()
        company = company or "the company"
        slug = _slug(company)
        now = datetime.now(timezone.utc)
        keys = [k for k in _POLICIES if k in q] or ["terms"]
        if "subscription" in q and "cancellation" not in keys:
            keys.append("cancellation")
        results: list[SearchResult] = []
        for i, k in enumerate(keys[:max_results]):
            title, body = _POLICIES[k]
            results.append(
                SearchResult(
                    title=f"[SIMULATED] {company} - {title}",
                    # example.com is reserved for documentation: this URL is intentionally not real.
                    url=f"https://example.com/simulated/{slug}/{k}",
                    snippet=body[:140],
                    content=f"{company} {title}. {body}",
                    retrieved_at=now,
                    confidence=round(0.62 - 0.04 * i, 2),
                    published=None,
                    is_simulated=True,
                )
            )
        return results
