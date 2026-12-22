"""Curated Indian consumer-protection knowledge base.

DEMO / MOCK MODE ONLY. In real mode (MOCK_MODE=false) the Rights agent does NOT read this table: it retrieves
from official documents the operator ingests (see ``app/rag`` and ``knowledge/README.md``). These entries were
written from model memory in Phase 1 and have never been checked against the official text.

IMPORTANT: Entries are *pointers*, written in neutral wording. They are NOT a substitute for the
official text. Each entry is therefore marked ``needs_verification`` until a human verifies it
against the official source (India Code / Department of Consumer Affairs). The system never
generates a section number that is not in this table.

To extend: append entries here (or load more from the vector store) and add the official URL.
"""

from dataclasses import dataclass, field

INDIA_CODE = "https://www.indiacode.nic.in/"
CONSUMER_AFFAIRS = "https://consumeraffairs.nic.in/"
NCH_URL = "https://consumerhelpline.gov.in/"
E_JAGRITI_URL = "https://e-jagriti.gov.in/"

CPA = "Consumer Protection Act, 2019"
ECOM = "Consumer Protection (E-Commerce) Rules, 2020"
JURIS = "Consumer Protection (Jurisdiction of the District Commission, the State Commission and the National Commission) Rules, 2021"

ALL = "all"


@dataclass(frozen=True)
class KBEntry:
    id: str
    instrument: str
    provision: str
    title: str
    summary: str
    concepts: tuple[str, ...]
    categories: tuple[str, ...] = (ALL,)
    ecommerce_only: bool = False
    url: str = INDIA_CODE
    source_type: str = "legal"
    verified: bool = False  # flip to True only after human verification against official text
    keywords: tuple[str, ...] = field(default_factory=tuple)

    @property
    def label(self) -> str:
        return f"{self.instrument} - {self.provision}"


KB: tuple[KBEntry, ...] = (
    KBEntry(
        id="cpa-2-9",
        instrument=CPA,
        provision="Section 2(9)",
        title="Consumer rights",
        summary="Defines the rights of consumers, including the right to be informed about the "
        "quality and price of goods or services, the right to be heard, and the right to seek "
        "redressal against unfair trade practices.",
        concepts=("consumer rights", "right to seek redressal", "right to be informed"),
        keywords=("refund", "information", "redressal", "unfair", "complaint"),
    ),
    KBEntry(
        id="cpa-2-10",
        instrument=CPA,
        provision="Section 2(10)",
        title="Defect",
        summary="Describes a 'defect' as a fault or imperfection in the quality, quantity, "
        "potency, purity or standard of goods.",
        concepts=("defective goods", "defect"),
        categories=("defective_product", "warranty_rejected", "refund_denied", "return_refused"),
        keywords=("defect", "faulty", "broken", "damaged", "not working", "warranty"),
    ),
    KBEntry(
        id="cpa-2-11",
        instrument=CPA,
        provision="Section 2(11)",
        title="Deficiency (in service)",
        summary="Describes 'deficiency' as a shortcoming or inadequacy in the quality, nature or "
        "manner of performance of a service.",
        concepts=("deficiency in service",),
        categories=(
            "service_not_delivered", "unresponsive_support", "incorrect_billing",
            "subscription_dispute", "unfair_cancellation", "delayed_delivery",
        ),
        keywords=("service", "support", "billing", "booking", "hotel", "airline", "subscription"),
    ),
    KBEntry(
        id="cpa-2-46",
        instrument=CPA,
        provision="Section 2(46)",
        title="Unfair contract",
        summary="Addresses contract terms that may be one-sided, such as excessive security "
        "deposits or disproportionate penalties for breach.",
        concepts=("unfair contract terms", "unfair cancellation charges"),
        categories=("unfair_cancellation", "subscription_dispute", "incorrect_billing"),
        keywords=("cancellation", "penalty", "charges", "terms", "deposit"),
    ),
    KBEntry(
        id="cpa-2-47",
        instrument=CPA,
        provision="Section 2(47)",
        title="Unfair trade practice",
        summary="Describes unfair trade practices, which include (among other things) refusing "
        "to take back or refund for defective goods or deficient services and not issuing bills "
        "or receipts.",
        concepts=("unfair trade practice", "refusal to refund", "refusal to take back goods"),
        categories=(
            "refund_denied", "return_refused", "defective_product", "warranty_rejected",
            "incorrect_billing", "subscription_dispute", "unfair_cancellation",
            "delayed_delivery", "service_not_delivered",
        ),
        keywords=("refund", "return", "refuse", "denied", "bill", "receipt"),
    ),
    KBEntry(
        id="cpa-ch6",
        instrument=CPA,
        provision="Chapter VI (Product Liability)",
        title="Product liability",
        summary="Sets out liability of product manufacturers, service providers and sellers for "
        "harm caused by defective products or deficient services.",
        concepts=("product liability",),
        categories=("defective_product", "warranty_rejected"),
        keywords=("injury", "harm", "defective", "unsafe", "hazard"),
    ),
    KBEntry(
        id="cpa-34",
        instrument=CPA,
        provision="Section 34",
        title="Jurisdiction of the District Commission",
        summary="Deals with the jurisdiction of the District Commission, including pecuniary "
        "limits and where a complaint may be filed (for example where the complainant resides "
        "or personally works for gain).",
        concepts=("district commission jurisdiction", "where to file"),
        keywords=("commission", "jurisdiction", "file", "court"),
    ),
    KBEntry(
        id="cpa-35",
        instrument=CPA,
        provision="Section 35",
        title="Manner of filing a complaint",
        summary="Describes how a consumer complaint may be filed before the Commission, "
        "including electronically.",
        concepts=("filing a consumer complaint", "electronic filing"),
        url=E_JAGRITI_URL,
        keywords=("file", "commission", "e-jagriti", "complaint"),
    ),
    KBEntry(
        id="cpa-69",
        instrument=CPA,
        provision="Section 69",
        title="Limitation period",
        summary="Provides a limitation period (two years from the date on which the cause of "
        "action arose) for filing a complaint, with provision for the Commission to condone "
        "delay for sufficient cause.",
        concepts=("limitation period", "time limit to file"),
        keywords=("time", "limit", "deadline", "delay", "limitation"),
    ),
    KBEntry(
        id="jur-2021",
        instrument=JURIS,
        provision="Pecuniary jurisdiction rules",
        title="Pecuniary jurisdiction by consideration paid",
        summary="Allocates complaints to the District, State or National Commission based on the "
        "value of the consideration paid for the goods or services.",
        concepts=("pecuniary jurisdiction",),
        keywords=("amount", "value", "commission", "jurisdiction"),
    ),
    KBEntry(
        id="ecom-4",
        instrument=ECOM,
        provision="Rule 4",
        title="Obligations of marketplace e-commerce entities",
        summary="Sets obligations for marketplace e-commerce entities, including having a "
        "grievance redressal mechanism and a grievance officer who acknowledges and addresses "
        "consumer complaints within prescribed timelines.",
        concepts=("marketplace obligations", "grievance officer", "grievance redressal"),
        categories=(
            "refund_denied", "return_refused", "delayed_delivery", "defective_product",
            "unresponsive_support", "unfair_cancellation", "incorrect_billing",
        ),
        ecommerce_only=True,
        url=CONSUMER_AFFAIRS,
        keywords=("marketplace", "ecommerce", "e-commerce", "online", "grievance officer", "seller"),
    ),
    KBEntry(
        id="ecom-5",
        instrument=ECOM,
        provision="Rule 5",
        title="Duties of sellers on a marketplace",
        summary="Sets duties of sellers on marketplace platforms, including not refusing to take "
        "back goods or withdraw services, or refusing refunds, where goods are defective, "
        "deficient or not as described.",
        concepts=("seller duties", "refusal to refund or take back"),
        categories=("refund_denied", "return_refused", "defective_product", "delayed_delivery"),
        ecommerce_only=True,
        url=CONSUMER_AFFAIRS,
        keywords=("seller", "return", "refund", "not as described"),
    ),
    KBEntry(
        id="nch-guidance",
        instrument="Department of Consumer Affairs, Government of India",
        provision="National Consumer Helpline (guidance)",
        title="National Consumer Helpline - pre-litigation grievance redressal",
        summary="A pre-litigation mechanism where grievances against companies can be registered "
        "and taken up with the company. It is not a court or commission.",
        concepts=("pre-litigation grievance", "convergence with companies"),
        source_type="portal",
        url=NCH_URL,
        keywords=("grievance", "helpline", "nch", "pre-litigation", "complaint"),
    ),
    KBEntry(
        id="ejagriti-guidance",
        instrument="Department of Consumer Affairs, Government of India",
        provision="e-Jagriti (guidance)",
        title="e-Jagriti - consumer commission case filing portal",
        summary="Portal for filing and tracking formal consumer commission cases online.",
        concepts=("online case filing", "consumer commission"),
        source_type="portal",
        url=E_JAGRITI_URL,
        keywords=("e-jagriti", "commission", "case", "filing"),
    ),
)

KB_BY_ID = {e.id: e for e in KB}
