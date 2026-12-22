from tests.conftest import API, COMPLAINT


def test_create_and_get(client, auth, complaint):
    assert complaint["status"] == "draft"
    assert complaint["transaction_amount"] == "4999.00"
    r = client.get(f"{API}/complaints/{complaint['id']}", headers=auth)
    assert r.status_code == 200 and r.json()["company_name"] == COMPLAINT["company_name"]


def test_validation(client, auth):
    bad = {**COMPLAINT, "category": "nonsense"}
    r = client.post(f"{API}/complaints", json=bad, headers=auth)
    assert r.status_code == 422
    assert any(d["field"] == "category" for d in r.json()["error"]["details"])
    r = client.post(f"{API}/complaints", json={**COMPLAINT, "transaction_date": "2999-01-01"}, headers=auth)
    assert r.status_code == 422
    r = client.post(f"{API}/complaints", json={**COMPLAINT, "transaction_amount": "-5"}, headers=auth)
    assert r.status_code == 422
    r = client.post(f"{API}/complaints", json={"title": "x"}, headers=auth)
    assert r.status_code == 422


def test_list_search_filter_sort_paginate(client, auth):
    for i, (co, cat, amt) in enumerate(
        [("Zeta Airlines", "delayed_delivery", "100"), ("Alpha Hotels", "unfair_cancellation", "900"),
         ("Mid Telecom", "incorrect_billing", "500")]
    ):
        r = client.post(f"{API}/complaints", headers=auth, json={
            **COMPLAINT, "title": f"Complaint number {i}", "company_name": co, "category": cat,
            "transaction_amount": amt})
        assert r.status_code == 201
    r = client.get(f"{API}/complaints", headers=auth)
    assert r.json()["total"] == 3
    r = client.get(f"{API}/complaints?q=alpha", headers=auth)
    assert [c["company_name"] for c in r.json()["items"]] == ["Alpha Hotels"]
    r = client.get(f"{API}/complaints?category=incorrect_billing", headers=auth)
    assert r.json()["total"] == 1
    r = client.get(f"{API}/complaints?sort=transaction_amount&order=asc", headers=auth)
    assert [c["transaction_amount"] for c in r.json()["items"]] == ["100.00", "500.00", "900.00"]
    r = client.get(f"{API}/complaints?page=2&page_size=2", headers=auth)
    assert len(r.json()["items"]) == 1 and r.json()["total"] == 3
    assert client.get(f"{API}/complaints?sort=password", headers=auth).status_code == 422
    assert client.get(f"{API}/complaints?status=resolved", headers=auth).json()["total"] == 0


def test_update_and_status_rules(client, auth, complaint):
    cid = complaint["id"]
    r = client.patch(f"{API}/complaints/{cid}", json={"desired_resolution": "Replacement"}, headers=auth)
    assert r.status_code == 200 and r.json()["desired_resolution"] == "Replacement"
    # Users cannot jump to arbitrary workflow states.
    assert client.patch(f"{API}/complaints/{cid}", json={"status": "approved"}, headers=auth).status_code == 422
    assert client.patch(f"{API}/complaints/{cid}", json={"status": "resolved"}, headers=auth).json()["status"] == "resolved"


def test_timeline_records_events(client, auth, complaint):
    client.patch(f"{API}/complaints/{complaint['id']}", json={"title": "Updated title here"}, headers=auth)
    r = client.get(f"{API}/complaints/{complaint['id']}/timeline", headers=auth)
    kinds = [e["event_type"] for e in r.json()]
    assert kinds[0] == "complaint_created" and "complaint_updated" in kinds


def test_delete(client, auth, complaint):
    cid = complaint["id"]
    assert client.delete(f"{API}/complaints/{cid}", headers=auth).status_code == 204
    assert client.get(f"{API}/complaints/{cid}", headers=auth).status_code == 404


def test_ownership_is_enforced_everywhere(client, auth, other_auth, complaint):
    cid = complaint["id"]
    ev = client.post(f"{API}/complaints/{cid}/evidence", headers=auth,
                     files={"file": ("invoice.txt", b"Invoice total Rs 4,999", "text/plain")})
    assert ev.status_code == 201
    eid = ev.json()["id"]

    # Other user gets 404 (not 403) on every resource, so existence is not leaked.
    assert client.get(f"{API}/complaints/{cid}", headers=other_auth).status_code == 404
    assert client.patch(f"{API}/complaints/{cid}", json={"title": "hacked title"}, headers=other_auth).status_code == 404
    assert client.delete(f"{API}/complaints/{cid}", headers=other_auth).status_code == 404
    assert client.get(f"{API}/complaints/{cid}/timeline", headers=other_auth).status_code == 404
    assert client.get(f"{API}/complaints/{cid}/evidence", headers=other_auth).status_code == 404
    assert client.post(f"{API}/complaints/{cid}/evidence", headers=other_auth,
                       files={"file": ("a.txt", b"hello world", "text/plain")}).status_code == 404
    for method, path in [("GET", f"/evidence/{eid}"), ("GET", f"/evidence/{eid}/download"),
                         ("DELETE", f"/evidence/{eid}"), ("POST", f"/evidence/{eid}/reprocess")]:
        assert client.request(method, f"{API}{path}", headers=other_auth).status_code == 404, path
    assert client.patch(f"{API}/evidence/{eid}", json={"category": "invoice"}, headers=other_auth).status_code == 404
    assert client.get(f"{API}/complaints", headers=other_auth).json()["total"] == 0
    assert client.get(f"{API}/evidence", headers=other_auth).json() == []
    # Owner is unaffected
    assert client.get(f"{API}/complaints/{cid}", headers=auth).status_code == 200


def test_dashboard_reflects_database(client, auth):
    s = client.get(f"{API}/dashboard/summary", headers=auth).json()
    assert s["total_complaints"] == 0 and s["status_distribution"] == []
    a = client.post(f"{API}/complaints", json=COMPLAINT, headers=auth).json()
    client.post(f"{API}/complaints", json=COMPLAINT, headers=auth)
    client.patch(f"{API}/complaints/{a['id']}", json={"status": "resolved"}, headers=auth)
    s = client.get(f"{API}/dashboard/summary", headers=auth).json()
    assert s["total_complaints"] == 2 and s["active_complaints"] == 1 and s["resolved_complaints"] == 1
    assert {d["status"]: d["count"] for d in s["status_distribution"]} == {"draft": 1, "resolved": 1}
    assert len(s["recent_activity"]) >= 2


def test_status_filter_accepts_lists_and_the_active_keyword(client, auth, complaint):
    from tests.conftest import API

    cid = complaint["id"]
    assert client.get(f"{API}/complaints?status=active", headers=auth).json()["total"] == 1
    assert client.get(f"{API}/complaints?status=draft,resolved", headers=auth).json()["total"] == 1
    assert client.get(f"{API}/complaints?status=resolved,closed", headers=auth).json()["total"] == 0
    assert client.get(f"{API}/complaints?status=investigating", headers=auth).json()["total"] == 0
    client.patch(f"{API}/complaints/{cid}", json={"status": "resolved"}, headers=auth)
    assert client.get(f"{API}/complaints?status=active", headers=auth).json()["total"] == 0
    assert client.get(f"{API}/complaints?status=active,resolved", headers=auth).json()["total"] == 1
