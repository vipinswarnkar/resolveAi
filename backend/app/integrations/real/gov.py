from typing import Any

from app.integrations.base import GovernmentComplaintProvider, SubmissionPreparation
from app.integrations.gov_guidance import build_preparation


class NCHGuidedSubmissionProvider(GovernmentComplaintProvider):
    """Real-mode National Consumer Helpline provider.

    Guided only: no public submission API is assumed and CAPTCHA / login is never bypassed.
    If an official API becomes available, implement it here without touching callers.
    """

    name = "nch-guided"
    channel = "nch"

    def prepare(self, package: dict[str, Any]) -> SubmissionPreparation:
        return build_preparation("nch", package, simulated=False)


class EJagratiGuidedSubmissionProvider(GovernmentComplaintProvider):
    name = "e-jagriti-guided"
    channel = "e_jagriti"

    def prepare(self, package: dict[str, Any]) -> SubmissionPreparation:
        return build_preparation("e_jagriti", package, simulated=False)


class CompanyGuidedProvider(GovernmentComplaintProvider):
    name = "company-guided"
    channel = "company_support"

    def prepare(self, package: dict[str, Any]) -> SubmissionPreparation:
        return build_preparation("company_support", package, simulated=False)
