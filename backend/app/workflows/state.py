"""Shared LangGraph state. All values are JSON-serialisable (Pydantic dumped with mode='json')
so any checkpointer (SQLite / Postgres / memory) can persist them."""

import operator
from typing import Annotated, Any, TypedDict


def merge_dict(a: dict | None, b: dict | None) -> dict:
    return {**(a or {}), **(b or {})}


class WorkflowState(TypedDict, total=False):
    # identity
    complaint_id: str
    user_id: str
    investigation_id: str
    today: str
    # inputs
    complaint_description: str
    facts: dict[str, Any]
    user_answers: dict[str, str]
    evidence_files: list[dict[str, Any]]
    # agent results
    intake_profile: dict[str, Any] | None
    missing_information: list[dict[str, Any]]
    evidence_analysis: dict[str, Any] | None
    policy_findings: dict[str, Any] | None
    consumer_rights_findings: dict[str, Any] | None
    eligibility_result: dict[str, Any] | None
    recommended_channel: str | None
    complaint_draft: dict[str, Any] | None
    filing_package: dict[str, Any] | None
    validation_result: dict[str, Any] | None
    # control
    _nch_submitted_on: str | None
    _nch_resolved: bool
    workflow_status: str
    human_approval: dict[str, Any] | None
    submission_details: dict[str, Any] | None
    next: str
    revision_note: str | None
    regen_count: int
    attempts: Annotated[dict[str, int], merge_dict]
    failed_agents: Annotated[list[str], operator.add]
    errors: Annotated[list[str], operator.add]
    execution_logs: Annotated[list[dict[str, Any]], operator.add]
