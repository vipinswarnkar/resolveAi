"""Deterministic eligibility and routing rules.

The LLM never decides the channel. It only explains the decision these pure functions make.
Thresholds that are product heuristics (not law) are named constants and surfaced as such.

Statutory figures (2-year limitation, pecuniary jurisdiction) are flagged
``needs_verification`` in outputs: confirm against the official text before relying on them.
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

# --- Product heuristics (NOT legal requirements) ----------------------------
COMPANY_RESPONSE_WAIT_DAYS = 7     # give the company a week before treating it as unresponsive
NCH_RESPONSE_WAIT_DAYS = 30        # allow ~a month for NCH convergence before commission filing

# --- Statutory references (verify against official text) --------------------
LIMITATION_YEARS = 2               # Consumer Protection Act, 2019, s.69 (verify)
DISTRICT_LIMIT = Decimal("5000000")      # up to Rs 50 lakh (verify; Jurisdiction Rules, 2021)
STATE_LIMIT = Decimal("20000000")        # up to Rs 2 crore


@dataclass
class ChannelDecision:
    channel: str
    alternatives: list[str] = field(default_factory=list)
    reasons: list[str] = field(default_factory=list)
    next_steps: list[str] = field(default_factory=list)


def add_years(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # 29 Feb
        return d.replace(year=d.year + years, day=28)


def limitation_status(cause_date: date | None, today: date) -> tuple[str, date | None]:
    if cause_date is None:
        return "unknown", None
    deadline = add_years(cause_date, LIMITATION_YEARS)
    return ("within_period" if today <= deadline else "possibly_expired"), deadline


def forum_for_amount(amount: float | None) -> str:
    if amount is None:
        return "Pecuniary jurisdiction cannot be determined without the amount paid."
    amt = Decimal(str(amount))
    if amt <= DISTRICT_LIMIT:
        forum = "District Consumer Disputes Redressal Commission"
    elif amt <= STATE_LIMIT:
        forum = "State Consumer Disputes Redressal Commission"
    else:
        forum = "National Consumer Disputes Redressal Commission"
    return (
        f"Based on the amount paid (Rs {amt:,.2f}), the likely forum is the {forum}. "
        "Pecuniary limits depend on the consideration paid and must be verified against the "
        "current Jurisdiction Rules."
    )


def days_between(earlier: date | None, later: date) -> int | None:
    return None if earlier is None else (later - earlier).days


def recommend_channel(
    *,
    prior_contact_date: date | None,
    nch_submitted_on: date | None,
    nch_resolved: bool,
    today: date,
) -> ChannelDecision:
    """Escalation ladder: company -> National Consumer Helpline -> consumer commission."""
    # Stage 3: NCH tried and still unresolved after the wait window -> formal commission.
    if nch_submitted_on is not None and not nch_resolved:
        waited = days_between(nch_submitted_on, today) or 0
        if waited >= NCH_RESPONSE_WAIT_DAYS:
            return ChannelDecision(
                channel="e_jagriti",
                alternatives=["nch"],
                reasons=[
                    f"A National Consumer Helpline grievance was submitted {waited} days ago "
                    "and is recorded as unresolved.",
                    "e-Jagriti is the channel for formal consumer commission proceedings, which "
                    "follow when pre-litigation routes have not worked.",
                ],
                next_steps=[
                    "Prepare the commission filing draft and supporting documents.",
                    "Confirm limitation and pecuniary jurisdiction before filing.",
                    "Consider consulting a legal professional before filing.",
                ],
            )
        return ChannelDecision(
            channel="nch",
            alternatives=["e_jagriti"],
            reasons=[
                f"Your National Consumer Helpline grievance is {waited} days old; allow up to "
                f"~{NCH_RESPONSE_WAIT_DAYS} days (a product guideline, not a legal deadline) "
                "before escalating."
            ],
            next_steps=["Follow up on the existing NCH docket and record the response."],
        )

    # Stage 2: company contacted and either ignored us or refused -> NCH.
    if prior_contact_date is not None:
        waited = days_between(prior_contact_date, today) or 0
        if waited >= COMPANY_RESPONSE_WAIT_DAYS:
            return ChannelDecision(
                channel="nch",
                alternatives=["company_support", "e_jagriti"],
                reasons=[
                    f"You contacted the company {waited} days ago and the issue is unresolved.",
                    "The National Consumer Helpline is a pre-litigation grievance mechanism that "
                    "engages the company on your behalf; it is not a court or commission.",
                ],
                next_steps=[
                    "Submit the grievance on the National Consumer Helpline portal.",
                    "Record the docket number and follow up after ~30 days.",
                ],
            )
        return ChannelDecision(
            channel="company_support",
            alternatives=["nch"],
            reasons=[
                f"You contacted the company only {waited} days ago. Allow at least "
                f"{COMPANY_RESPONSE_WAIT_DAYS} days (a product guideline) before escalating."
            ],
            next_steps=["Send a follow-up to the company and keep the proof of sending."],
        )

    # Stage 1: no prior contact -> always go to the company first.
    return ChannelDecision(
        channel="company_support",
        alternatives=["nch"],
        reasons=[
            "No earlier complaint to the company is recorded. Grievance bodies and commissions "
            "generally expect you to have raised the issue with the company first.",
        ],
        next_steps=[
            "Send the complaint to the company's customer support / grievance officer in writing.",
            "Keep a dated copy and any acknowledgement or ticket number.",
        ],
    )
