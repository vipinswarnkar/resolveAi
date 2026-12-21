"""Shared guided-preparation content for NCH and e-Jagriti.

We deliberately do NOT assume either portal exposes a public submission API. ResolveAI prepares
the package; the user files it on the official portal themselves (login / OTP / CAPTCHA included)
and records the reference number back in ResolveAI.
"""

from typing import Any

from app.integrations.base import SubmissionPreparation
from app.rules.knowledge_base import E_JAGRITI_URL, NCH_URL

CHANNEL_LABELS = {
    "company_support": "Company customer support / grievance officer",
    "nch": "National Consumer Helpline (pre-litigation grievance)",
    "e_jagriti": "e-Jagriti (consumer commission filing)",
}


def _checklist(items: list[tuple[str, bool]]) -> list[dict[str, Any]]:
    return [{"label": label, "required": req, "done": False} for label, req in items]


def build_preparation(
    channel: str, package: dict[str, Any], *, simulated: bool
) -> SubmissionPreparation:
    company = package.get("company_name", "the company")
    amount = package.get("transaction_amount")
    fields = {
        "company_name": company,
        "product_or_service": package.get("product_or_service"),
        "order_reference": package.get("order_reference"),
        "transaction_amount": amount,
        "transaction_date": package.get("transaction_date"),
        "grievance_text": package.get("draft_text", ""),
        "desired_resolution": package.get("desired_resolution"),
        "evidence_files": package.get("evidence_files", []),
    }
    sim_note = (
        "SIMULATED: this preparation package was generated in mock mode. No grievance has been "
        "filed anywhere."
        if simulated
        else "Guided preparation only. ResolveAI does not file on your behalf."
    )

    if channel == "nch":
        return SubmissionPreparation(
            channel=channel,
            portal_name="National Consumer Helpline",
            portal_url=NCH_URL,
            is_simulated=simulated,
            steps=[
                f"Open the official portal: {NCH_URL}",
                "Register or log in yourself (OTP / CAPTCHA must be completed by you).",
                "Start a new grievance and select the sector and company.",
                "Copy the approved grievance text from ResolveAI into the description field.",
                "Enter the transaction details exactly as shown below.",
                "Attach your evidence files (check the portal's current format and size limits).",
                "Submit, then note the docket / reference number shown by the portal.",
                "Record the docket number in ResolveAI so we can track follow-ups.",
            ],
            checklist=_checklist(
                [
                    ("Approved grievance text ready to paste", True),
                    ("Order / invoice / booking reference at hand", True),
                    ("Evidence files downloaded from the Evidence Vault", True),
                    ("Proof you contacted the company first (if any)", False),
                    ("Phone number / email for portal verification", True),
                ]
            ),
            fields=fields,
            warnings=[
                "NCH is a pre-litigation grievance mechanism, not a court or commission.",
                "Do not share OTPs or passwords with anyone, including ResolveAI.",
            ],
            note=sim_note,
        )

    if channel == "e_jagriti":
        return SubmissionPreparation(
            channel=channel,
            portal_name="e-Jagriti",
            portal_url=E_JAGRITI_URL,
            is_simulated=simulated,
            steps=[
                f"Open the official portal: {E_JAGRITI_URL}",
                "Register or log in yourself (identity verification, OTP and any CAPTCHA are completed by you).",
                "Confirm the correct Commission (District / State / National) for your claim value.",
                "Check the current filing fee schedule on the portal for your claim value.",
                "Prepare the complaint in the portal's format using the draft as a starting point.",
                "Upload supporting documents and an index of annexures.",
                "Review everything, then submit; note the case / diary number.",
                "Record the reference number in ResolveAI.",
            ],
            checklist=_checklist(
                [
                    ("Commission filing preparation draft reviewed", True),
                    ("Limitation period checked (consider legal advice)", True),
                    ("Pecuniary jurisdiction confirmed", True),
                    ("Evidence annexures indexed and numbered", True),
                    ("Proof of earlier grievance (company / NCH docket)", True),
                    ("Filing fee paid as per the current schedule", True),
                ]
            ),
            fields=fields,
            warnings=[
                "e-Jagriti starts formal consumer commission proceedings.",
                "Consider consulting a legal professional before filing.",
            ],
            note=sim_note,
        )

    return SubmissionPreparation(
        channel="company_support",
        portal_name=CHANNEL_LABELS["company_support"],
        portal_url="",
        is_simulated=simulated,
        steps=[
            f"Find {company}'s grievance officer / support email or in-app support form.",
            "Send the approved complaint in writing; keep a dated copy.",
            "Attach the evidence listed in the draft.",
            "Save the ticket or acknowledgement number and record it in ResolveAI.",
            "Allow about a week for a response before escalating.",
        ],
        checklist=_checklist(
            [
                ("Company grievance/support contact located", True),
                ("Approved complaint text ready", True),
                ("Evidence files attached", True),
                ("Ticket / acknowledgement number saved", False),
            ]
        ),
        fields=fields,
        warnings=[],
        note=sim_note,
    )
