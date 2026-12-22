"""Public demo endpoints (404 unless DEMO_MODE=true)."""
from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel, Field

from app.api.deps import CurrentUser, DbSession
from app.api.routes.auth import _with_cookie
from app.core.config import get_settings
from app.core.context import get_client_ip
from app.core.rate_limit import auth_rate_limit
from app.demo.scenarios import SCENARIOS
from app.schemas.auth import TokenResponse, UserOut
from app.services import demo
from app.services.auth import AuthService

router = APIRouter(prefix="/demo", tags=["Public demo"])


class DemoScenarioOut(BaseModel):
    key: str
    title: str
    company_name: str
    category: str
    summary: str
    evidence_files: list[str]


class DemoInfoOut(BaseModel):
    enabled: bool
    session_ttl_hours: int = 0
    max_complaints: int = 0
    max_evidence_per_complaint: int = 0
    max_upload_kb: int = 0
    scenarios: list[DemoScenarioOut] = []
    default_scenario: str = demo.DEFAULT_SCENARIO


class DemoSessionRequest(BaseModel):
    scenario: str | None = Field(default=None, max_length=60)


class DemoSessionOut(BaseModel):
    user: UserOut
    tokens: TokenResponse
    complaint_id: str


class ComplaintRef(BaseModel):
    complaint_id: str


def _scenarios() -> list[DemoScenarioOut]:
    return [DemoScenarioOut(key=s.key, title=s.title, company_name=s.company_name, category=s.category,
                            summary=s.description, evidence_files=[e.filename for e in s.evidence])
            for s in SCENARIOS]


@router.get("/info", response_model=DemoInfoOut, summary="Is this the public demo, and what are its limits?")
def info() -> DemoInfoOut:
    s = get_settings()
    if not s.demo_mode:
        return DemoInfoOut(enabled=False)
    return DemoInfoOut(enabled=True, session_ttl_hours=s.demo_session_ttl_hours, max_complaints=s.demo_max_complaints,
                       max_evidence_per_complaint=s.demo_max_evidence_per_complaint, max_upload_kb=s.demo_max_upload_kb,
                       scenarios=_scenarios())


@router.post("/session", response_model=DemoSessionOut, status_code=status.HTTP_201_CREATED,
             dependencies=[Depends(auth_rate_limit)],
             summary="Start a guest session with a sample complaint (no sign-up)")
def start_session(data: DemoSessionRequest, db: DbSession, response: Response) -> DemoSessionOut:
    user, complaint = demo.create_session(db, data.scenario, get_client_ip())
    tokens = _with_cookie(response, AuthService(db).issue_tokens(user))
    return DemoSessionOut(user=UserOut.model_validate(user), tokens=tokens, complaint_id=str(complaint.id))


@router.post("/reset", response_model=ComplaintRef,
             summary="Delete this guest's data and restore the starting sample complaint")
def reset(data: DemoSessionRequest, user: CurrentUser, db: DbSession) -> ComplaintRef:
    return ComplaintRef(complaint_id=str(demo.reset(db, user, data.scenario).id))


@router.post("/samples", response_model=ComplaintRef, status_code=status.HTTP_201_CREATED,
             summary="Add another sample complaint (within the guest's limits)")
def add_sample(data: DemoSessionRequest, user: CurrentUser, db: DbSession) -> ComplaintRef:
    return ComplaintRef(complaint_id=str(demo.add_sample(db, user, data.scenario).id))
