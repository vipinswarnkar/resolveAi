"""The five example scenarios run end to end through the real workflow in mock mode."""

import pytest

from app.demo.scenarios import SCENARIOS
from tests.conftest import API


@pytest.mark.parametrize("s", SCENARIOS, ids=[s.key for s in SCENARIOS])
def test_scenario_runs_to_the_approval_checkpoint(client, auth, s):
    cid = client.post(f"{API}/complaints", json=s.payload(), headers=auth).json()["id"]
    for ev in s.evidence_files():
        r = client.post(f"{API}/complaints/{cid}/evidence", headers=auth, data={"category": ev.category},
                        files={"file": (ev.filename, ev.text.encode(), "text/plain")})
        assert r.status_code == 201, r.text

    inv = client.post(f"{API}/complaints/{cid}/investigate", headers=auth).json()
    assert inv["workflow_status"] == "awaiting_approval", inv.get("error_message")
    assert inv["is_simulated"] is True
    assert inv["intake_result"]["category"] == s.category
    assert inv["eligibility_result"]["recommended_channel"] == s.expected_channel

    # Every cited provision is from the curated list and flagged for verification; no real policy is claimed.
    for f in inv["rights_result"]["findings"]:
        assert f["verification_status"] == "needs_verification" and f["kb_id"]
    assert all("[SIMULATED]" in x["title"] for x in inv["sources"] if x["source_type"] == "policy")

    # The evidence agent found what the documents actually say (amount and order reference match the complaint).
    ev = inv["evidence_result"]
    assert ev["documents"] and all(d["text_available"] for d in ev["documents"])
    assert ev["inconsistencies"] == [], ev["inconsistencies"]  # documents and complaint agree

    # The draft is grounded: nothing fails validation, and it names the company and the user's own amount.
    d = client.get(f"{API}/complaints/{cid}/draft", headers=auth).json()
    assert d["validation_status"] != "fail", d["validation_warnings"]
    assert s.company_name in d["content"]
    assert s.amount_display in d["content"]

    # Nothing is filed until the user approves.
    assert client.get(f"{API}/complaints/{cid}/submission", headers=auth).status_code in (404, 200)
    sub = client.get(f"{API}/complaints/{cid}/submission", headers=auth)
    if sub.status_code == 200:
        assert sub.json()["status"] == "prepared" and not sub.json()["reference_number"]
