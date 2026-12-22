"""Opt-in pagination, filtering and X-Total-Count on the list endpoints."""
import pytest

from app.core import config
from tests.conftest import API, headers_for, register


@pytest.fixture
def admin_auth(client, monkeypatch):
    monkeypatch.setenv("ADMIN_EMAILS", "boss@example.com")
    config.get_settings.cache_clear()
    yield headers_for(register(client, "boss@example.com", "Boss"))
    config.get_settings.cache_clear()


def _upload(client, auth, cid, name, content=b"Invoice 123\nTotal Rs 5000\n", category=None):
    data = {"category": category} if category else None
    r = client.post(f"{API}/complaints/{cid}/evidence", headers=auth, files={"file": (name, content, "text/plain")}, data=data)
    assert r.status_code == 201, r.text
    return r.json()


def test_lists_are_unpaginated_by_default_and_report_the_total(client, auth, complaint):
    for i in range(3):
        _upload(client, auth, complaint["id"], f"bill{i}.txt")
    r = client.get(f"{API}/evidence", headers=auth)
    assert len(r.json()) == 3 and r.headers["x-total-count"] == "3"


def test_vault_limit_offset_are_stable_and_disjoint(client, auth, complaint):
    for i in range(5):
        _upload(client, auth, complaint["id"], f"bill{i}.txt")
    p1 = client.get(f"{API}/evidence?limit=2&offset=0", headers=auth)
    p2 = client.get(f"{API}/evidence?limit=2&offset=2", headers=auth)
    p3 = client.get(f"{API}/evidence?limit=2&offset=4", headers=auth)
    ids = [[i["id"] for i in p.json()] for p in (p1, p2, p3)]
    assert [len(x) for x in ids] == [2, 2, 1]
    assert len({i for x in ids for i in x}) == 5
    assert p1.headers["x-total-count"] == p2.headers["x-total-count"] == "5"


def test_vault_filters(client, auth, complaint):
    _upload(client, auth, complaint["id"], "invoice-march.txt", category="invoice")
    _upload(client, auth, complaint["id"], "chat-log.txt", category="screenshot")
    r = client.get(f"{API}/evidence?q=invoice", headers=auth)
    assert [i["original_filename"] for i in r.json()] == ["invoice-march.txt"] and r.headers["x-total-count"] == "1"
    r = client.get(f"{API}/evidence?category=screenshot", headers=auth)
    assert [i["original_filename"] for i in r.json()] == ["chat-log.txt"]
    assert client.get(f"{API}/evidence?q=nomatch", headers=auth).json() == []
    # LIKE wildcards in the search term are literal, not patterns
    assert client.get(f"{API}/evidence?q=%25", headers=auth).json() == []
    assert client.get(f"{API}/evidence?q=_", headers=auth).json() == []


def test_vault_is_scoped_to_the_owner_even_with_paging(client, auth, other_auth, complaint):
    _upload(client, auth, complaint["id"], "mine.txt")
    r = client.get(f"{API}/evidence?limit=50", headers=other_auth)
    assert r.json() == [] and r.headers["x-total-count"] == "0"


def test_invalid_paging_values_are_rejected(client, auth):
    for q in ("limit=0", "limit=501", "limit=-1", "offset=-1", "limit=abc"):
        assert client.get(f"{API}/evidence?{q}", headers=auth).status_code == 422, q


def test_per_complaint_lists_paginate(client, auth, complaint):
    cid = complaint["id"]
    for i in range(4):
        _upload(client, auth, cid, f"f{i}.txt")
    r = client.get(f"{API}/complaints/{cid}/evidence?limit=3", headers=auth)
    assert len(r.json()) == 3 and r.headers["x-total-count"] == "4"
    t = client.get(f"{API}/complaints/{cid}/timeline", headers=auth)
    total = int(t.headers["x-total-count"])
    assert total == len(t.json()) and total >= 5
    assert len(client.get(f"{API}/complaints/{cid}/timeline?limit=2&offset=1", headers=auth).json()) == 2
    only = client.get(f"{API}/complaints/{cid}/timeline?event_type=evidence_uploaded", headers=auth)
    assert only.json() and {e["event_type"] for e in only.json()} == {"evidence_uploaded"}


def test_drafts_submissions_follow_ups_paginate(client, auth, complaint):
    cid = complaint["id"]
    assert client.post(f"{API}/complaints/{cid}/investigate", headers=auth).status_code in (200, 202)
    for _ in range(2):
        assert client.post(f"{API}/complaints/{cid}/draft", headers=auth, json={}).status_code in (200, 201)
    r = client.get(f"{API}/complaints/{cid}/drafts?limit=1", headers=auth)
    assert len(r.json()) == 1 and int(r.headers["x-total-count"]) >= 3
    for i in range(3):
        assert client.post(f"{API}/complaints/{cid}/follow-ups", headers=auth,
                           json={"kind": "reminder", "note": f"n{i}"}).status_code == 201
    all_f = client.get(f"{API}/complaints/{cid}/follow-ups", headers=auth)
    assert all_f.headers["x-total-count"] == "3"
    assert len(client.get(f"{API}/complaints/{cid}/follow-ups?limit=2&offset=2", headers=auth).json()) == 1
    fid = all_f.json()[0]["id"]
    assert client.patch(f"{API}/complaints/{cid}/follow-ups/{fid}", headers=auth, json={"completed": True}).status_code == 200
    done = client.get(f"{API}/complaints/{cid}/follow-ups?completed=true", headers=auth)
    assert [f["id"] for f in done.json()] == [fid] and done.headers["x-total-count"] == "1"
    assert client.get(f"{API}/complaints/{cid}/submissions?limit=5", headers=auth).status_code == 200


def test_admin_lists_page_filter_and_my_activity(client, auth, admin_auth, complaint):
    client.post(f"{API}/complaints/{complaint['id']}/investigate", headers=auth)
    r = client.get(f"{API}/admin/executions?limit=2&agent=intake", headers=admin_auth)
    assert r.status_code == 200 and {x["agent_name"] for x in r.json()} <= {"intake"}
    assert int(r.headers["x-total-count"]) >= 1
    a = client.get(f"{API}/admin/audit?limit=1&offset=0&outcome=ok", headers=admin_auth)
    assert a.status_code == 200 and len(a.json()) <= 1 and int(a.headers["x-total-count"]) >= 1
    assert client.get(f"{API}/admin/audit?offset=-1", headers=admin_auth).status_code == 422
    act = client.get(f"{API}/auth/me/activity?limit=1", headers=auth)
    assert act.status_code == 200 and len(act.json()) <= 1 and int(act.headers["x-total-count"]) >= 1
    assert client.get(f"{API}/admin/executions", headers=auth).status_code == 403
