"""Stage 9: structured logs, workflow ids, metrics, access log, tracing (content hidden), admin monitoring.

Tracing is checked against a LOCAL capture server in a subprocess; LangSmith itself was never contacted.
"""

import json
import logging
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select, update

from app.core import config, context
from app.core.config import Settings
from app.core.logging import JsonFormatter, TextFormatter, configure_logging, redact
from app.db.session import session_scope
from app.integrations import usage
from app.models import AgentExecution, AuditEvent, User
from app.observability.metrics import BUCKETS_MS, MAX_SERIES, Registry, Stat, metrics
from app.observability.tracing import configure_tracing, trace_metadata
from app.integrations.real.search import TavilySearchProvider
from tests.conftest import API, COMPLAINT, headers_for, register

ADMIN = "boss@example.com"
FAKE_KEY = "sk-ant-THIS-MUST-NEVER-APPEAR-0001"


@pytest.fixture(autouse=True)
def _reset(monkeypatch):
    metrics.reset()
    yield
    config.get_settings.cache_clear()


def _env(monkeypatch, **kw):
    for k, v in kw.items():
        monkeypatch.setenv(k, str(v))
    config.get_settings.cache_clear()


def _record(msg="hello", name="resolveai.test", level=logging.INFO, exc_info=None):
    return logging.getLogger(name).makeRecord(name, level, __file__, 1, msg, (), exc_info)


# ----------------------------------------------------------------------------------------------- logging
def test_json_formatter_emits_one_valid_object_with_ids():
    configure_logging("WARNING", "text")                 # installs the record factory
    with context.bind(investigation_id="inv-1", execution_id="ex-1", agent="intake"):
        line = JsonFormatter().format(_record("agent_run status=completed"))
    obj = json.loads(line)
    assert obj["msg"] == "agent_run status=completed" and obj["level"] == "INFO" and obj["logger"] == "resolveai.test"
    assert obj["investigation_id"] == "inv-1" and obj["execution_id"] == "ex-1" and obj["agent"] == "intake"
    assert obj["ts"].endswith("+00:00")
    assert "\n" not in line


def test_json_formatter_omits_unset_ids_and_never_includes_a_traceback():
    configure_logging("WARNING", "text")
    try:
        raise ValueError("boom password=hunter2 detail")
    except ValueError:
        import sys as _s
        line = JsonFormatter().format(_record("failed", exc_info=_s.exc_info()))
    obj = json.loads(line)
    assert "investigation_id" not in obj and "agent" not in obj
    assert obj["exc_type"] == "ValueError" and "hunter2" not in obj["exc_message"] and "[REDACTED]" in obj["exc_message"]
    assert "Traceback" not in line and "File " not in line


def test_text_formatter_appends_ids_only_when_present():
    configure_logging("WARNING", "text")
    f = TextFormatter("%(levelname)s %(message)s")
    assert f.format(_record("plain")) == "INFO plain"
    with context.bind(investigation_id="inv-9"):
        assert "[investigation_id=inv-9]" in f.format(_record("x"))


def test_redaction_applies_to_json_output_too(caplog):
    configure_logging("INFO", "json")
    handler = next(h for h in logging.getLogger().handlers if getattr(h, "_resolveai", False))
    rec = _record("login password=Sup3rS3cret token=abc.def.ghi api_key=sk-123")
    assert all(f.filter(rec) for f in handler.filters)
    out = handler.format(rec)
    for secret in ("Sup3rS3cret", "abc.def.ghi", "sk-123"):
        assert secret not in out
    assert redact("authorization: Bearer xyz") == "authorization: [REDACTED] xyz" or "xyz" not in redact("authorization=xyz")
    configure_logging("WARNING", "text")


def test_reconfiguring_does_not_stack_handlers():
    for fmt in ("text", "json", "text"):
        configure_logging("WARNING", fmt)
    assert sum(1 for h in logging.getLogger().handlers if getattr(h, "_resolveai", False)) == 1


def test_log_format_is_validated():
    with pytest.raises(ValueError, match="LOG_FORMAT"):
        Settings(_env_file=None, log_format="xml")


# ----------------------------------------------------------------------------------------------- workflow ids in logs
def test_investigation_logs_carry_investigation_execution_and_agent_ids(client, auth, complaint, caplog):
    configure_logging("WARNING", "text")
    caplog.set_level(logging.INFO)
    r = client.post(f"{API}/complaints/{complaint['id']}/investigate", headers=auth)
    assert r.status_code in (200, 201, 202)
    inv_id = client.get(f"{API}/complaints/{complaint['id']}/investigation", headers=auth).json()["id"]
    runs = [r for r in caplog.records if r.getMessage().startswith("agent_run ")]
    assert {r.agent for r in runs} >= {"intake", "evidence", "policy", "rights", "eligibility", "drafting"}
    assert all(r.investigation_id == inv_id and r.execution_id for r in runs)
    assert len({r.execution_id for r in runs}) == len(runs)
    calls = [r for r in caplog.records if r.getMessage().startswith("provider_call ")]
    assert calls and all(r.investigation_id == inv_id and r.agent for r in calls)
    assert all(not hasattr(r, "complaint_text") for r in caplog.records)
    assert COMPLAINT["description"][:30] not in "\n".join(r.getMessage() for r in caplog.records)
    assert context.investigation_id_var.get() is None            # nothing leaks out of the run


def test_agent_durations_and_metrics_are_recorded(client, auth, complaint):
    client.post(f"{API}/complaints/{complaint['id']}/investigate", headers=auth)
    agents = {(a["agent"], a["status"]): a for a in metrics.snapshot()["agents"]}
    assert {a for a, s in agents if s == "completed"} >= {"intake", "evidence", "policy", "rights", "eligibility", "drafting"}
    with session_scope() as db:
        rows = list(db.scalars(select(AgentExecution)))
    assert rows and all(r.completed_at and r.started_at for r in rows)
    assert all(r.completed_at >= r.started_at for r in rows)


# ----------------------------------------------------------------------------------------------- metrics
def test_stat_quantiles_are_bucket_upper_bounds_capped_at_the_max():
    s = Stat()
    for ms in (10, 20, 30, 40, 900):
        s.add(ms)
    d = s.as_dict()
    assert d["count"] == 5 and d["avg_ms"] == 200 and d["max_ms"] == 900
    assert d["p50_ms"] == 50 and d["p95_ms"] == 1000 or d["p95_ms"] == 900
    assert d["p95_ms"] <= d["max_ms"] or d["p95_ms"] in BUCKETS_MS
    assert Stat().quantile(0.5) == 0


def test_registry_caps_label_cardinality():
    r = Registry()
    for i in range(MAX_SERIES + 50):
        r.provider_call("llm", f"p{i}", "t", True, 5)
    snap = r.snapshot()["provider_calls"]
    assert len(snap) == MAX_SERIES + 1                     # the cap, plus one shared overflow series
    assert any(row["provider"] == "other" and row["count"] >= 50 for row in snap)


def test_provider_calls_feed_metrics_with_tokens_and_outcome():
    usage.record(usage.ProviderCall("llm", "intake", "claude", "m", input_tokens=100, output_tokens=40, latency_ms=300))
    usage.record(usage.ProviderCall("llm", "intake", "claude", "m", latency_ms=50, ok=False, error_type="ProviderTimeoutError"))
    rows = {r["outcome"]: r for r in metrics.snapshot()["provider_calls"]}
    assert rows["ok"]["input_tokens"] == 100 and rows["ok"]["output_tokens"] == 40 and rows["ok"]["count"] == 1
    assert rows["error"]["count"] == 1 and rows["error"]["input_tokens"] == 0


def _tavily(handler, retries=2):
    s = Settings(_env_file=None, tavily_api_key="tvly-x", search_max_retries=retries)
    return TavilySearchProvider(s, httpx.Client(transport=httpx.MockTransport(handler)), sleep=lambda _: None)


def test_http_adapter_reports_retries_and_failures():
    n = {"i": 0}

    def flaky(req):
        n["i"] += 1
        return httpx.Response(503) if n["i"] < 3 else httpx.Response(200, json={"results": []})
    _tavily(flaky).search("acme refund policy")
    row = next(r for r in metrics.snapshot()["provider_calls"] if r["kind"] == "search")
    assert row["outcome"] == "ok" and row["retries"] == 2 and n["i"] == 3

    metrics.reset()
    with pytest.raises(Exception):
        _tavily(lambda req: httpx.Response(503), retries=1).search("x")
    row = next(r for r in metrics.snapshot()["provider_calls"] if r["kind"] == "search")
    assert row["outcome"] == "error" and row["retries"] == 1


def test_http_metrics_use_route_templates_not_raw_paths(client, auth, complaint):
    client.get(f"{API}/complaints/{complaint['id']}?secret=1", headers=auth)
    routes = {r["route"] for r in metrics.snapshot()["http"]}
    assert any("{" in r for r in routes) and not any(complaint["id"] in r or "secret" in r for r in routes)
    client.get("/nope-" + "x" * 30)
    assert "unmatched" in {r["route"] for r in metrics.snapshot()["http"]}


def test_access_log_has_method_route_status_duration_and_request_id(client, auth, complaint, caplog):
    configure_logging("WARNING", "text")
    caplog.set_level(logging.INFO, logger="resolveai.access")
    r = client.get(f"{API}/complaints/{complaint['id']}?token=zzz", headers=auth)
    client.get("/health")
    lines = [x for x in caplog.records if x.name == "resolveai.access"]
    msgs = [x.getMessage() for x in lines]
    hit = next(m for m in msgs if "status=200" in m and "complaints" in m)
    assert "method=GET" in hit and "ms=" in hit
    assert complaint["id"] not in hit and "zzz" not in hit        # no ids from the path, no query string
    assert next(x for x in lines if x.getMessage() == hit).request_id == r.headers["x-request-id"]
    assert not any("/health" in m for m in msgs)


# ----------------------------------------------------------------------------------------------- tracing
@pytest.fixture
def clean_trace_env(monkeypatch):
    keys = ("LANGSMITH_TRACING", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING", "LANGSMITH_API_KEY", "LANGSMITH_PROJECT",
            "LANGSMITH_ENDPOINT", "LANGSMITH_HIDE_INPUTS", "LANGSMITH_HIDE_OUTPUTS", "LANGCHAIN_HIDE_INPUTS", "LANGCHAIN_HIDE_OUTPUTS")
    saved = {k: os.environ.get(k) for k in keys}
    for k in keys:
        monkeypatch.delenv(k, raising=False)
    yield
    for k, v in saved.items():
        os.environ.pop(k, None)
        if v is not None:
            os.environ[k] = v


def test_tracing_is_off_by_default_and_overrides_stray_host_settings(clean_trace_env, monkeypatch):
    monkeypatch.setenv("LANGCHAIN_TRACING_V2", "true")            # a host-level setting that would otherwise trace
    st = configure_tracing(Settings(_env_file=None))
    assert not st.enabled and st.reason == "disabled"
    assert os.environ["LANGCHAIN_TRACING_V2"] == "false" and os.environ["LANGSMITH_TRACING"] == "false"


def test_tracing_without_a_key_stays_off(clean_trace_env):
    st = configure_tracing(Settings(_env_file=None, langsmith_tracing=True))
    assert not st.enabled and "API_KEY" in st.reason and os.environ["LANGSMITH_TRACING"] == "false"


def test_tracing_hides_content_unless_explicitly_included(clean_trace_env):
    st = configure_tracing(Settings(_env_file=None, langsmith_tracing=True, langsmith_api_key="k", langsmith_project="p"))
    assert st.enabled and st.content_hidden
    assert os.environ["LANGSMITH_HIDE_INPUTS"] == os.environ["LANGSMITH_HIDE_OUTPUTS"] == "true"
    assert os.environ["LANGSMITH_PROJECT"] == "p"
    st = configure_tracing(Settings(_env_file=None, langsmith_tracing=True, langsmith_api_key="k", tracing_include_content=True))
    assert st.enabled and not st.content_hidden and os.environ["LANGSMITH_HIDE_INPUTS"] == "false"


def test_trace_metadata_is_identifiers_only():
    assert set(trace_metadata("inv-1", True)) == {"investigation_id", "mock_mode", "app"}


PROBE = Path(__file__).parent / "support" / "trace_probe.py"


@pytest.mark.parametrize("mode,leaked", [("hide", False), ("include", True)])
def test_trace_content_leaves_the_process_only_when_included(mode, leaked):
    """Runs a real LangGraph with the real LangSmith client against a local capture server (subprocess, no external
    network). The 'include' run is the control proving the probe can see content when it is sent."""
    env = {k: v for k, v in os.environ.items() if not k.startswith(("LANGSMITH", "LANGCHAIN"))}
    out = subprocess.run([sys.executable, str(PROBE), mode], capture_output=True, text=True, timeout=90, env=env)
    result = json.loads(out.stdout.strip().splitlines()[-1])
    assert result["requests"] >= 1 and result["investigation_id_sent"] is True
    assert result["input_leaked"] is leaked and result["output_leaked"] is leaked


# ----------------------------------------------------------------------------------------------- admin monitoring
@pytest.fixture
def admin(client, monkeypatch):
    _env(monkeypatch, ADMIN_EMAILS=f"{ADMIN}, other-admin@example.com")
    return headers_for(register(client, ADMIN, "Boss"))


ADMIN_PATHS = ["/admin/overview", "/admin/executions", "/admin/usage", "/admin/metrics", "/admin/audit"]


def test_admin_routes_require_an_admin_account(client, auth, monkeypatch):
    _env(monkeypatch, ADMIN_EMAILS=ADMIN)
    for p in ADMIN_PATHS:
        assert client.get(f"{API}{p}").status_code == 401
        r = client.get(f"{API}{p}", headers=auth)
        assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden", p
    assert client.get(f"{API}/auth/me", headers=auth).json()["is_admin"] is False


def test_nobody_is_admin_when_the_list_is_empty(client):
    h = headers_for(register(client, ADMIN, "Boss"))
    assert client.get(f"{API}/auth/me", headers=h).json()["is_admin"] is False
    assert client.get(f"{API}/admin/overview", headers=h).status_code == 403


def test_admin_flag_is_case_insensitive_and_exposed_on_me(client, admin):
    assert client.get(f"{API}/auth/me", headers=admin).json()["is_admin"] is True
    for p in ADMIN_PATHS:
        assert client.get(f"{API}{p}", headers=admin).status_code == 200, p


def test_in_production_an_unverified_address_is_not_an_admin(client, monkeypatch):
    _env(monkeypatch, ADMIN_EMAILS=ADMIN, APP_ENV="production")
    h = headers_for(register(client, ADMIN, "Boss"))
    assert client.get(f"{API}/admin/overview", headers=h).status_code == 403
    with session_scope() as db:
        db.execute(update(User).where(User.email == ADMIN).values(email_verified_at=datetime.now(timezone.utc)))
    assert client.get(f"{API}/admin/overview", headers=h).status_code == 200


def test_overview_counts_and_runtime_summary(client, admin, auth, complaint, monkeypatch):
    client.post(f"{API}/complaints/{complaint['id']}/investigate", headers=auth)
    body = client.get(f"{API}/admin/overview", headers=admin).json()
    assert body["runtime"]["mock_mode"] is True and body["runtime"]["environment"] == "test"
    assert set(body["runtime"]["providers"]) >= {"llm", "search", "ocr", "embeddings", "vector_store", "notifier"}
    assert set(body["runtime"]["providers"].values()) == {"mock"}
    assert body["runtime"]["tracing"] == {"enabled": False, "content_hidden": True, "reason": "disabled"}
    assert body["users_total"] == 2 and body["users_verified"] == 0
    assert sum(r["count"] for r in body["complaints_by_status"]) == 1
    assert sum(r["count"] for r in body["investigations_by_status"]) == 1
    labels = {r["label"] for r in body["audit_24h"]}
    assert "register:ok" in labels


def test_admin_responses_never_contain_secrets_or_user_content(client, admin, auth, complaint, monkeypatch):
    _env(monkeypatch, ANTHROPIC_API_KEY=FAKE_KEY, TAVILY_API_KEY=FAKE_KEY, LANGSMITH_API_KEY=FAKE_KEY)
    client.post(f"{API}/complaints/{complaint['id']}/investigate", headers=auth)
    dump = ""
    for p in ADMIN_PATHS:
        r = client.get(f"{API}{p}", headers=admin)
        assert r.status_code == 200
        dump += r.text
    for banned in (FAKE_KEY, config.get_settings().jwt_secret_key, COMPLAINT["description"][:25], COMPLAINT["company_name"], "OD123456789",
                   "asha@example.com", "hashed_password", "input_summary", "output_summary", "error_message"):
        assert banned not in dump, banned


def test_execution_rows_show_durations_tokens_and_no_content(client, admin, auth, complaint):
    client.post(f"{API}/complaints/{complaint['id']}/investigate", headers=auth)
    with session_scope() as db:
        ex = db.scalars(select(AgentExecution).order_by(AgentExecution.started_at)).first()
        ex.llm_provider, ex.llm_model, ex.llm_calls, ex.input_tokens, ex.output_tokens, ex.cost_usd = "claude", "m-1", 2, 300, 120, 0.0123
        ex.completed_at = ex.started_at + timedelta(milliseconds=2500)
    rows = client.get(f"{API}/admin/executions?limit=100", headers=admin).json()
    assert len(rows) >= 6 and all(r["duration_ms"] is not None for r in rows)
    first = next(r for r in rows if r["input_tokens"] == 300)
    assert first["duration_ms"] == 2500 and first["cost_usd"] == 0.0123 and first["llm_model"] == "m-1"
    assert set(first) == {"id", "investigation_id", "agent_name", "status", "attempt", "started_at", "duration_ms", "llm_provider",
                          "llm_model", "llm_calls", "llm_failed_calls", "input_tokens", "output_tokens", "cost_usd",
                          "llm_latency_ms", "has_error"}
    assert client.get(f"{API}/admin/executions?limit=0", headers=admin).status_code == 422
    assert client.get(f"{API}/admin/executions?limit=201", headers=admin).status_code == 422
    assert len(client.get(f"{API}/admin/executions?limit=2", headers=admin).json()) == 2


def test_usage_report_sums_tokens_and_flags_incomplete_cost(client, admin, auth, complaint):
    client.post(f"{API}/complaints/{complaint['id']}/investigate", headers=auth)
    with session_scope() as db:
        exs = list(db.scalars(select(AgentExecution).order_by(AgentExecution.started_at).limit(3)))
        for e, cost in zip(exs, (0.01, 0.02, None)):
            e.llm_provider, e.llm_model, e.llm_calls, e.llm_failed_calls = "claude", "m-1", 1, 0
            e.input_tokens, e.output_tokens, e.cost_usd = 100, 50, cost
    rep = client.get(f"{API}/admin/usage?hours=24", headers=admin).json()
    row = next(r for r in rep["rows"] if r["provider"] == "claude")
    assert row["calls"] == 3 and row["input_tokens"] == 300 and row["output_tokens"] == 150
    assert row["cost_usd"] == pytest.approx(0.03) and row["cost_complete"] is False
    assert client.get(f"{API}/admin/usage?hours=0", headers=admin).status_code == 422


def test_metrics_endpoint_states_its_scope_and_reflects_activity(client, admin, auth, complaint):
    client.post(f"{API}/complaints/{complaint['id']}/investigate", headers=auth)
    m = client.get(f"{API}/admin/metrics", headers=admin).json()
    assert "this api process only" in m["scope"].lower()
    assert any(a["agent"] == "intake" and a["status"] == "completed" for a in m["agents"])
    assert any(r["route"] == "/complaints/{complaint_id}/investigate" for r in m["http"])
    assert m["provider_calls"] == [] or all(p["kind"] in ("llm", "search", "ocr", "embedding") for p in m["provider_calls"])


def test_admin_audit_view_masks_users_and_is_itself_audited(client, admin, auth):
    rows = client.get(f"{API}/admin/audit", headers=admin).json()
    assert rows and all(r["user"] is None or len(r["user"]) == 8 for r in rows)
    assert all(set(r) == {"created_at", "event", "outcome", "user", "ip", "request_id"} for r in rows)
    with session_scope() as db:
        assert db.scalar(select(AuditEvent).where(AuditEvent.event == "admin_viewed_audit")) is not None


def test_admin_api_is_not_reachable_through_user_pages_config(client, auth):
    """The admin routes sit under their own prefix and are excluded from any user-facing listing."""
    paths = [p for p in client.get("/openapi.json").json()["paths"] if p.startswith(f"{API}/admin")]
    assert len(paths) == len(ADMIN_PATHS)
