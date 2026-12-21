"""Five realistic example complaints used by the seed script and the scenario tests.

All people, companies and order numbers are fictional. Dates are offsets from "today" so the escalation rules
(for example 'contacted the company more than 7 days ago') behave the same whenever the demo is run.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any


@dataclass(frozen=True)
class EvidenceFile:
    filename: str
    category: str
    text: str


@dataclass(frozen=True)
class Scenario:
    key: str
    title: str
    company_name: str
    category: str
    description: str
    product_or_service: str
    order_reference: str
    amount: str
    purchased_days_ago: int
    desired_resolution: str
    contacted_days_ago: int | None = None
    contact_summary: str | None = None
    evidence: list[EvidenceFile] = field(default_factory=list)
    # What the deterministic rules should recommend, for tests and documentation.
    expected_channel: str = "company_support"

    @property
    def amount_display(self) -> str:
        """The amount as it appears in documents and drafts, e.g. 4,999.00."""
        return f"{float(self.amount):,.2f}"

    def evidence_files(self, today: date | None = None) -> list[EvidenceFile]:
        """Evidence with the purchase date filled in so documents agree with the complaint's dates."""
        today = today or date.today()
        when = (today - timedelta(days=self.purchased_days_ago)).strftime("%d/%m/%Y")
        return [EvidenceFile(e.filename, e.category, e.text.replace("{DATE}", when)) for e in self.evidence]

    def payload(self, today: date | None = None) -> dict[str, Any]:
        today = today or date.today()
        return {
            "title": self.title, "company_name": self.company_name, "category": self.category,
            "description": self.description, "product_or_service": self.product_or_service,
            "order_reference": self.order_reference, "transaction_amount": self.amount,
            "transaction_date": (today - timedelta(days=self.purchased_days_ago)).isoformat(),
            "desired_resolution": self.desired_resolution,
            "prior_contact_date": (today - timedelta(days=self.contacted_days_ago)).isoformat()
            if self.contacted_days_ago is not None else None,
            "prior_contact_summary": self.contact_summary,
        }


def _invoice(company: str, order: str, item: str, amount: str, when: str = "{DATE}") -> str:
    """``{DATE}`` is replaced with the purchase date (dd/mm/yyyy) when the scenario is instantiated."""
    return (f"TAX INVOICE\nSold by: {company}\nOrder ID: {order}\nDate: {when}\n{item}\nTotal Rs {amount}\n")


SCENARIOS: list[Scenario] = [
    Scenario(
        key="defective_refund_rejected",
        title="Refund rejected for headphones that stopped working",
        company_name="Acme Electronics Pvt Ltd", category="defective_product",
        description=("I bought wireless headphones. The left earcup stopped producing sound after five days. "
                     "I raised a return request but the company rejected the refund, saying the product was damaged by me. "
                     "The product was unused apart from normal listening and I have photos of the unmarked casing."),
        product_or_service="Wireless headphones", order_reference="OD240115001", amount="4999.00", purchased_days_ago=45,
        desired_resolution="Full refund of Rs 4,999", contacted_days_ago=30,
        contact_summary="Raised a return request online and emailed support twice. The refund was rejected both times.",
        evidence=[
            EvidenceFile("invoice.txt", "invoice", _invoice("Acme Electronics Pvt Ltd", "OD240115001", "Wireless headphones", "4,999.00")),
            EvidenceFile("support_reply.txt", "email", "From: support@acme.example\nWe are unable to process a refund for this order as the product shows signs of damage.\n"),
        ],
        expected_channel="nch",
    ),
    Scenario(
        key="delayed_delivery",
        title="Washing machine not delivered 3 weeks after the promised date",
        company_name="HomeMart Retail Pvt Ltd", category="delayed_delivery",
        description=("I paid in full for a washing machine with a promised delivery date. Three weeks later it has not arrived "
                     "and the tracking page has shown 'dispatch pending' since the day of purchase. Nobody has given a new date."),
        product_or_service="Front-load washing machine", order_reference="HM-77310", amount="32490.00", purchased_days_ago=28,
        desired_resolution="Delivery within 3 days or a full refund of Rs 32,490",
        evidence=[EvidenceFile("order_confirmation.txt", "order_confirmation", _invoice("HomeMart Retail Pvt Ltd", "HM-77310", "Front-load washing machine - delivery promised in 7 days", "32,490.00"))],
        expected_channel="company_support",
    ),
    Scenario(
        key="warranty_rejected",
        title="Warranty claim rejected for a laptop with a failed motherboard",
        company_name="ByteWorks Computers", category="warranty_rejected",
        description=("My laptop stopped turning on eight months after purchase, within the one-year warranty. The service centre "
                     "rejected the claim citing liquid damage, but there are no indicators and I never spilled anything. "
                     "They have not shared an inspection report."),
        product_or_service="14-inch laptop", order_reference="BW-5521908", amount="58900.00", purchased_days_ago=240,
        desired_resolution="Free repair or replacement under warranty", contacted_days_ago=12,
        contact_summary="Visited the service centre and emailed twice. Asked for the inspection report and did not receive it.",
        evidence=[
            EvidenceFile("invoice.txt", "invoice", _invoice("ByteWorks Computers", "BW-5521908", "14-inch laptop, 1 year warranty", "58,900.00")),
            EvidenceFile("warranty_card.txt", "warranty", "ByteWorks Computers - Warranty card\nCovers manufacturing defects for 12 months from the date of purchase.\n"),
        ],
        expected_channel="nch",
    ),
    Scenario(
        key="subscription_billing",
        title="Charged after cancelling a streaming subscription",
        company_name="StreamNow Digital Services", category="subscription_dispute",
        description=("I cancelled my subscription before the renewal date and received a cancellation confirmation. "
                     "I was still charged for another month and the app now shows the subscription as active."),
        product_or_service="Premium streaming subscription", order_reference="SN-INV-88231", amount="649.00", purchased_days_ago=9,
        desired_resolution="Refund of the Rs 649 charged after cancellation", contacted_days_ago=3,
        contact_summary="Sent a message via the in-app help form; received an automated reply only.",
        evidence=[EvidenceFile("payment_record.txt", "payment_record", "UPI payment\nPaid to: StreamNow Digital Services\nReference: SN-INV-88231\nAmount Rs 649.00\n")],
        expected_channel="company_support",
    ),
    Scenario(
        key="hotel_cancellation_refund",
        title="Hotel kept the full amount after a cancellation made a week in advance",
        company_name="Seaside Resorts", category="unfair_cancellation",
        description=("I cancelled a booking seven days before check-in, well inside the free-cancellation window shown when I booked. "
                     "The hotel confirmed the cancellation but refused to refund the prepaid amount, citing a non-refundable policy "
                     "that was not displayed at booking."),
        product_or_service="Three-night hotel booking", order_reference="BK-2025-30911", amount="18500.00", purchased_days_ago=60,
        desired_resolution="Refund of Rs 18,500 as per the cancellation terms shown at booking", contacted_days_ago=40,
        contact_summary="Emailed the hotel and called the front desk several times. They repeated that the booking is non-refundable.",
        evidence=[
            EvidenceFile("booking_confirmation.txt", "order_confirmation", _invoice("Seaside Resorts", "BK-2025-30911", "3 nights, free cancellation up to 3 days before check-in", "18,500.00")),
            EvidenceFile("hotel_email.txt", "email", "From: reservations@seaside.example\nWe confirm cancellation. The booking is non-refundable and we are unable to refund this amount.\n"),
        ],
        expected_channel="nch",
    ),
]

BY_KEY = {s.key: s for s in SCENARIOS}
