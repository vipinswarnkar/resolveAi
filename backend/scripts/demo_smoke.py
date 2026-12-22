"""End-to-end check of a RUNNING demo deployment, over HTTP, exactly as a recruiter's browser would use it.

    python scripts/demo_smoke.py --api-url https://resolveai-api.onrender.com
    python scripts/demo_smoke.py --api-url http://localhost:8000 --frontend-origin http://localhost:5173

It starts a guest session, uploads evidence, runs the eight-agent investigation, approves the draft, reads the tracker,
resets the demo, and proves that a second guest cannot see the first one's data and that anonymous and administrator
access is refused. Every check prints PASS or FAIL; the exit code is 1 if anything failed. It creates (and finally resets)
only guest data, which the server deletes by itself.

The first request may take about a minute on a free host that was asleep: --wake-timeout controls how long it waits.
"""
from __future__ import annotations

import argparse
import sys
import time

import httpx

API = "/api/v1"
failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    print(f"  {'PASS' if ok else 'FAIL'}  {name}{('  -> ' + detail) if (detail and not ok) else ''}")
    if not ok:
        failures.append(name)
    return ok


def wait_awake(c: httpx.Client, timeout: float) -> bool:
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        try:
            r = c.get("/health", timeout=15)
            if r.status_code == 200:
                print(f"  server answered after {time.monotonic() - t0:.1f}s")
                return True
        except httpx.HTTPError:
            pass
        time.sleep(3)
    return False


def poll(c: httpx.Client, url: str, h: dict, until, timeout: float = 120):
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        r = c.get(url, headers=h)
        if r.status_code == 200 and until(r.json()):
            return r.json()
        time.sleep(1.5)
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api-url", default="http://localhost:8000")
    ap.add_argument("--frontend-origin", default=None, help="if given, also check that this origin (and only this one) passes CORS")
    ap.add_argument("--wake-timeout", type=float, default=120)
    a = ap.parse_args()

    with httpx.Client(base_url=a.api_url.rstrip("/"), timeout=60) as c:
        print("1. Server")
        if not check("server wakes and answers /health", wait_awake(c, a.wake_timeout)):
            return 1
        h = c.get("/health").json()
        check("database up", h.get("database") == "up", str(h))
        check("storage up", h.get("storage") == "up", str(h))
        check("MOCK_MODE and DEMO_MODE are on", h.get("mock_mode") is True and h.get("demo_mode") is True, str(h))
        check("/health/ready is 200", c.get("/health/ready").status_code == 200)
        info = c.get(f"{API}/demo/info").json()
        check("demo info lists the sample complaints", info.get("enabled") and len(info.get("scenarios", [])) >= 1)

        print("2. Protection")
        check("anonymous access to complaints is refused", c.get(f"{API}/complaints").status_code == 401)
        check("anonymous access to admin is refused", c.get(f"{API}/admin/overview").status_code in (401, 403))
        r = c.post(f"{API}/auth/register", json={"name": "X Y", "email": "smoke@example.com", "password": "Passw0rd!xyz"})
        check("open sign-up is closed", r.status_code == 403, f"{r.status_code} {r.text[:120]}")
        if a.frontend_origin:
            ok = c.options(f"{API}/demo/session", headers={"Origin": a.frontend_origin, "Access-Control-Request-Method": "POST"})
            check("CORS allows the frontend origin", ok.headers.get("access-control-allow-origin") == a.frontend_origin, str(dict(ok.headers)))
            bad = c.options(f"{API}/demo/session", headers={"Origin": "https://evil.example.org", "Access-Control-Request-Method": "POST"})
            check("CORS refuses another origin", "access-control-allow-origin" not in bad.headers)

        print("3. Guest session")
        s = c.post(f"{API}/demo/session", json={})
        if not check("guest session starts", s.status_code == 201, f"{s.status_code} {s.text[:200]}"):
            return 1
        d = s.json()
        auth = {"Authorization": f"Bearer {d['tokens']['access_token']}"}
        cid = d["complaint_id"]
        check("guest is not an administrator", d["user"]["is_admin"] is False and d["user"]["is_demo"] is True)
        check("guest cannot reach admin", c.get(f"{API}/admin/overview", headers=auth).status_code == 403)
        ev = c.get(f"{API}/complaints/{cid}/evidence", headers=auth).json()
        check("sample evidence is attached", len(ev) >= 1, str(ev)[:120])
        dl = c.get(f"{API}/evidence/{ev[0]['id']}/download", headers=auth) if ev else None
        check("evidence file can be downloaded", bool(dl) and dl.status_code == 200 and len(dl.content) > 20)

        print("4. Upload rules")
        up = lambda name, data, mime="text/plain": c.post(f"{API}/complaints/{cid}/evidence", headers=auth, files={"file": (name, data, mime)})  # noqa: E731
        check("a program file is rejected", up("setup.exe", b"MZ\x90\x00\x03\x00", "application/octet-stream").status_code in (415, 422))
        check("an oversize file is rejected", up("big.txt", b"a" * (2 * 1024 * 1024)).status_code in (413, 422))
        check("a valid note is accepted", up("note.txt", b"Follow-up email from the seller dated today.").status_code == 201)

        print("5. Eight-agent workflow")
        r = c.post(f"{API}/complaints/{cid}/investigate", headers=auth)
        check("investigation starts (202)", r.status_code == 202, r.text[:160])
        inv = poll(c, f"{API}/complaints/{cid}/investigation", auth, lambda j: j["workflow_status"] in ("awaiting_approval", "failed", "needs_info"))
        if not check("workflow reaches the approval gate", bool(inv) and inv["workflow_status"] == "awaiting_approval", str(inv and inv["workflow_status"])):
            return 1
        ran = {e["agent_name"] for e in inv["executions"]}
        check("six agents ran before approval", {"intake", "evidence", "policy", "rights", "eligibility", "drafting"} <= ran, str(sorted(ran)))
        check("output is labelled simulated", inv["is_simulated"] is True)
        events = c.get(f"{API}/complaints/{cid}/investigation/events", headers=auth).json()["events"]
        check("supervisor routing events were recorded", any(e["event_type"] == "supervisor_routed" for e in events))
        check("sources carry a verification label", all(s_["verification_status"] for s_ in inv["sources"]) and len(inv["sources"]) > 0)
        check("no verified legal citation is invented", all(s_["verification_status"] != "verified_source" for s_ in inv["sources"]))

        print("6. Draft, approval, tracking")
        dr = c.get(f"{API}/complaints/{cid}/draft", headers=auth)
        check("draft exists", dr.status_code == 200 and len(dr.json().get("content", "")) > 100)
        before = c.get(f"{API}/complaints/{cid}/tracker", headers=auth).json()
        check("nothing is filed before approval", before["stage"] == "awaiting_approval" and before["reference_number"] is None, before["stage"])
        ap_ = c.post(f"{API}/complaints/{cid}/approve-draft", headers=auth)
        check("approval succeeds", ap_.status_code == 200, ap_.text[:160])
        inv2 = poll(c, f"{API}/complaints/{cid}/investigation", auth, lambda j: j["workflow_status"] in ("completed", "failed"))
        check("filing agent completes after approval", bool(inv2) and inv2["workflow_status"] == "completed")
        after = c.get(f"{API}/complaints/{cid}/tracker", headers=auth).json()
        check("tracker shows guided filing, never a filed confirmation", after["stage"] == "ready_to_file" and after["reference_number"] is None, str(after["stage"]))

        print("7. Isolation")
        d2 = c.post(f"{API}/demo/session", json={}).json()
        other = {"Authorization": f"Bearer {d2['tokens']['access_token']}"}
        check("a second guest cannot open the first guest's complaint", c.get(f"{API}/complaints/{cid}", headers=other).status_code == 404)
        check("a second guest cannot download the first guest's evidence", ev and c.get(f"{API}/evidence/{ev[0]['id']}/download", headers=other).status_code in (403, 404))
        check("a second guest lists only their own complaints", [x["id"] for x in c.get(f"{API}/complaints", headers=other).json()["items"]] == [d2["complaint_id"]])

        print("8. Reset")
        rs = c.post(f"{API}/demo/reset", json={}, headers=auth)
        check("reset succeeds", rs.status_code == 200, rs.text[:160])
        items = c.get(f"{API}/complaints", headers=auth).json()["items"]
        check("reset leaves exactly the starting sample", len(items) == 1 and items[0]["status"] == "draft")
        check("the old complaint is gone", c.get(f"{API}/complaints/{cid}", headers=auth).status_code == 404)
        c.post(f"{API}/demo/reset", json={}, headers=other)

    print()
    if failures:
        print(f"{len(failures)} check(s) FAILED: " + "; ".join(failures))
        return 1
    print("All checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
