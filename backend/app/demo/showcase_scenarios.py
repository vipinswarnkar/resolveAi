"""Five scenarios for the frontend-only portfolio demo (``VITE_DEMO_MODE=true``).

Everything here is fictional: companies, people, order numbers, amounts. ``scripts/record_demo_fixtures.py`` runs each scenario
through the REAL mock-mode backend (API, database, rules, evidence extractors and the LangGraph workflow) and writes the
responses to ``frontend/src/demo/fixtures``. The browser then replays those recorded responses, so the structure and the
deterministic findings match what the backend produces. Nothing is generated in the browser.

Two scenarios deliberately contain a mismatch between the complaint and its documents (a different purchase total, a different
order number), so the evidence agent's inconsistency detection has something to show.
"""

from app.demo.scenarios import EvidenceFile, Scenario, _invoice

SHOWCASE: list[Scenario] = [
    Scenario(
        key="damaged_ecommerce_product",
        title="Dinner set arrived with broken pieces; replacement refused",
        company_name="KartNest Online Pvt Ltd", category="defective_product",
        description=("I ordered a 24-piece ceramic dinner set. The parcel arrived with the outer box crushed and five plates and two bowls "
                     "broken. I reported it the same day with photos. The company first asked for an unboxing video, which I did not have, "
                     "and then refused a replacement and refund, saying damage in transit is not covered."),
        product_or_service="24-piece ceramic dinner set", order_reference="KN-60418822", amount="3299.00", purchased_days_ago=16,
        desired_resolution="Replacement of the damaged pieces or a full refund of Rs 3,299", contacted_days_ago=9,
        contact_summary="Reported damage through the app with photos on the day of delivery, then emailed support twice.",
        evidence=[
            EvidenceFile("order_confirmation.txt", "order_confirmation", _invoice("KartNest Online Pvt Ltd", "KN-60418822", "24-piece ceramic dinner set", "3,299.00")),
            EvidenceFile("delivery_note.txt", "other", "DELIVERY NOTE\nOrder ID: KN-60418822\nDelivered on {DATE}\nPackage condition at handover: outer carton dented\n"),
            EvidenceFile("support_reply.txt", "email", "From: care@kartnest.example\nWe are unable to offer a replacement or refund without an unboxing video. Damage in transit is not covered under our policy.\n"),
        ],
        expected_channel="nch",
    ),
    Scenario(
        key="refund_not_received",
        title="Refund promised in seven days still not credited after three weeks",
        company_name="QuickBazaar Retail Pvt Ltd", category="refund_denied",
        description=("I returned a pair of running shoes and the courier confirmed pickup. The company emailed that my refund would be "
                     "credited within seven days. Three weeks later nothing has arrived, the order page shows 'refund initiated', and the "
                     "bank statement shows a smaller credit than I paid."),
        product_or_service="Running shoes", order_reference="QB-2209174", amount="2450.00", purchased_days_ago=34,
        desired_resolution="Credit of the remaining Rs 2,450 to my original payment method", contacted_days_ago=14,
        contact_summary="Chased through the help chat three times; each time I was told the refund was initiated.",
        evidence=[
            EvidenceFile("order_invoice.txt", "invoice", _invoice("QuickBazaar Retail Pvt Ltd", "QB-2209174", "Running shoes", "2,540.00")),
            EvidenceFile("refund_promise.txt", "email", "From: help@quickbazaar.example\nYour return has been received. The refund will be credited within 7 days.\n"),
            EvidenceFile("bank_statement.txt", "payment_record", "BANK STATEMENT EXTRACT\nCredit from QUICKBAZAAR RETAIL\nRef QB-2209174\nAmount Rs 1,150.00\n"),
        ],
        expected_channel="nch",
    ),
    Scenario(
        key="defective_electronic_product",
        title="Smartwatch battery swelled within warranty; service centre refused",
        company_name="PulseTech Wearables Pvt Ltd", category="defective_product",
        description=("Four months after purchase the battery of my smartwatch swelled and pushed the screen off its frame. The device "
                     "is inside the twelve-month warranty. The service centre refused the claim, saying the swelling was caused by an "
                     "unapproved charger. I only ever used the charger from the box."),
        product_or_service="Smartwatch with AMOLED display", order_reference="PT-WS-554201", amount="7999.00", purchased_days_ago=120,
        desired_resolution="Replacement under warranty, or a full refund of Rs 7,999", contacted_days_ago=20,
        contact_summary="Took it to the authorised service centre and followed up by email; no inspection report was shared.",
        evidence=[
            EvidenceFile("invoice.txt", "invoice", _invoice("PulseTech Wearables Pvt Ltd", "PT-WS-554201", "Smartwatch, 12 month warranty", "7,999.00")),
            EvidenceFile("warranty_card.txt", "warranty", "PulseTech Wearables - Limited warranty\nCovers manufacturing defects for 12 months from the date of purchase.\n"),
            EvidenceFile("service_ticket.txt", "email", "From: service@pulsetech.example\nService ticket closed. The claim is rejected because the device shows signs of misuse with an unapproved charger.\n"),
        ],
        expected_channel="nch",
    ),
    Scenario(
        key="service_not_delivered",
        title="Paid for an online course that was never activated",
        company_name="SkillBridge Learning Pvt Ltd", category="service_not_delivered",
        description=("I paid for a three-month data-analysis course that the website said would be available within 24 hours. "
                     "Eighteen days later I still have no login. Support keeps saying the account is 'being provisioned' and has not "
                     "given a date or offered a refund."),
        product_or_service="Three-month online data analysis course", order_reference="SB-INV-70415", amount="12000.00", purchased_days_ago=18,
        desired_resolution="Immediate activation or a full refund of Rs 12,000", contacted_days_ago=10,
        contact_summary="Wrote to support four times; every reply was a templated message saying the account is being provisioned.",
        evidence=[
            EvidenceFile("payment_record.txt", "payment_record", "UPI payment\nPaid to: SkillBridge Learning\nReference: SB-INV-70415\nDate: {DATE}\nAmount Rs 12,000.00\n"),
            EvidenceFile("welcome_email.txt", "email", "From: hello@skillbridge.example\nThank you for enrolling. Your course access will be activated within 24 hours.\n"),
        ],
        expected_channel="nch",
    ),
    Scenario(
        key="misleading_advertisement",
        title="'Free installation' advertised, then charged at delivery",
        company_name="CoolBreeze Appliances Pvt Ltd", category="other",
        description=("The advertisement and product page for a split air conditioner promised free standard installation. At delivery the "
                     "installer demanded an extra payment for installation and said the free offer applied only to a different model. "
                     "I have a screenshot of the advertisement from the day I ordered."),
        product_or_service="1.5 ton split air conditioner", order_reference="CB-AC-318820", amount="3500.00", purchased_days_ago=11,
        desired_resolution="Refund of the Rs 3,500 installation charge as advertised", contacted_days_ago=5,
        contact_summary="Called the customer line and emailed; was told the offer terms are 'subject to model'.",
        evidence=[
            EvidenceFile("advert_screenshot.txt", "screenshot", "Screenshot of product page captured on {DATE}\nSplit AC 1.5 ton - FREE standard installation included\n"),
            EvidenceFile("installation_receipt.txt", "receipt", _invoice("CoolBreeze Appliances Pvt Ltd", "CB-AC-3188", "Installation charge", "3,500.00")),
            EvidenceFile("support_email.txt", "email", "From: support@coolbreeze.example\nThe free installation offer is subject to model and city. The installation charge is payable.\n"),
        ],
        expected_channel="company_support",
    ),
]

SHOWCASE_BY_KEY = {s.key: s for s in SHOWCASE}
