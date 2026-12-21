import hashlib
from typing import Any

from app.integrations.base import (
    GovernmentComplaintProvider,
    SimulatedSubmission,
    SubmissionPreparation,
)
from app.integrations.gov_guidance import build_preparation

_PREFIX = {"nch": "SIM-NCH", "e_jagriti": "SIM-EJ", "company_support": "SIM-TKT"}


class MockGovernmentProvider(GovernmentComplaintProvider):
    """Mock-mode provider. Everything it returns is labelled SIMULATED."""

    name = "mock-government"
    is_simulated = True

    def __init__(self, channel: str = "nch") -> None:
        self.channel = channel

    def prepare(self, package: dict[str, Any]) -> SubmissionPreparation:
        return build_preparation(self.channel, package, simulated=True)

    def simulate_submit(self, package: dict[str, Any]) -> SimulatedSubmission:
        digest = hashlib.sha1(
            f"{self.channel}:{package.get('complaint_id', '')}:{package.get('draft_text', '')[:50]}"
            .encode()
        ).hexdigest()[:8].upper()
        return SimulatedSubmission(
            reference_number=f"{_PREFIX.get(self.channel, 'SIM')}-{digest}",
            message=(
                "SIMULATED submission (mock mode). Nothing was filed with any government portal "
                "or company. This reference number is fake and for demonstration only."
            ),
        )
