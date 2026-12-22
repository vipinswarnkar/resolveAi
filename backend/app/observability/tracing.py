"""Optional LangSmith tracing, off unless explicitly enabled and never carrying complaint content by default.

LangGraph/LangChain read LANGSMITH_* environment variables, so enabling is done by exporting them from our settings
(one source of truth). A trace of this workflow would normally contain the full state: the complaint text, extracted
evidence, drafts. Unless ``TRACING_INCLUDE_CONTENT=true`` the client is told to hide every run's inputs and outputs, so a
trace shows only the structure of the run (node names, timings, status, errors) and the identifiers we attach
(investigation id, mock-mode flag). Whether LangSmith itself then receives anything sensitive is **not verified live**.
"""

import logging
import os
from dataclasses import dataclass

from app.core.config import Settings, get_settings

logger = logging.getLogger("resolveai.tracing")

_LEGACY = ("LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING")
_HIDE = ("LANGSMITH_HIDE_INPUTS", "LANGSMITH_HIDE_OUTPUTS", "LANGCHAIN_HIDE_INPUTS", "LANGCHAIN_HIDE_OUTPUTS")


@dataclass(frozen=True)
class TracingStatus:
    enabled: bool
    content_hidden: bool
    reason: str | None = None


def configure_tracing(s: Settings | None = None) -> TracingStatus:
    s = s or get_settings()
    if not s.langsmith_tracing:
        # Also switch off the legacy variables, so a stray host-level setting cannot enable tracing behind our back.
        os.environ["LANGSMITH_TRACING"] = "false"
        for k in _LEGACY:
            os.environ[k] = "false"
        return TracingStatus(False, True, "disabled")
    if not s.langsmith_api_key:
        os.environ["LANGSMITH_TRACING"] = "false"
        for k in _LEGACY:
            os.environ[k] = "false"
        logger.warning("tracing_requested_without_api_key tracing stays off")
        return TracingStatus(False, True, "LANGSMITH_API_KEY is not set")
    hide = "false" if s.tracing_include_content else "true"
    os.environ["LANGSMITH_TRACING"] = "true"
    os.environ["LANGSMITH_API_KEY"] = s.langsmith_api_key
    os.environ["LANGSMITH_PROJECT"] = s.langsmith_project
    if s.langsmith_endpoint:
        os.environ["LANGSMITH_ENDPOINT"] = s.langsmith_endpoint
    for k in _HIDE:
        os.environ[k] = hide
    for k in _LEGACY:
        os.environ[k] = "true"
    if s.tracing_include_content:
        logger.warning("tracing_includes_content complaint text and documents WILL be sent to LangSmith")
    else:
        logger.info("tracing_enabled content_hidden=true project=%s", s.langsmith_project)
    return TracingStatus(True, not s.tracing_include_content, None)


def trace_metadata(investigation_id: str, mock_mode: bool) -> dict:
    """Identifiers only. Never put complaint fields, names or emails in here."""
    return {"investigation_id": investigation_id, "mock_mode": mock_mode, "app": "resolveai"}
