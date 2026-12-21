"""Create a demo account with the five example complaints, investigated in MOCK_MODE.

Talks to a RUNNING API over HTTP, exactly as the web app does (so it also checks the deployment end to end):

    python scripts/seed_demo.py --base-url http://localhost:8000 --email demo@resolveai.local

The password is generated and printed once. Refuses to run unless the API reports mock_mode=true.
"""

import argparse
import secrets
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.demo.scenarios import SCENARIOS  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://localhost:8000")
    ap.add_argument("--email", default="demo@resolveai.local")
    ap.add_argument("--password", default=None, help="default: a random one is generated and printed")
    a = ap.parse_args()
    password = a.password or secrets.token_urlsafe(12) + "a1"

    with httpx.Client(base_url=a.base_url, timeout=60) as c:
        h = c.get("/health").json()
        if not h.get("mock_mode"):
            print("Refusing to seed: the API is not in MOCK_MODE.", file=sys.stderr)
            return 2
        r = c.post("/api/v1/auth/register", json={"name": "Demo User", "email": a.email, "password": password})
        if r.status_code == 409:
            print(f"{a.email} already exists; sign in with its password, or choose another --email.", file=sys.stderr)
            return 1
        r.raise_for_status()
        auth = {"Authorization": f"Bearer {r.json()['tokens']['access_token']}"}
        for s in SCENARIOS:
            cid = c.post("/api/v1/complaints", json=s.payload(), headers=auth).raise_for_status().json()["id"]
            for ev in s.evidence_files():
                c.post(f"/api/v1/complaints/{cid}/evidence", headers=auth, data={"category": ev.category},
                       files={"file": (ev.filename, ev.text.encode(), "text/plain")}).raise_for_status()
            inv = c.post(f"/api/v1/complaints/{cid}/investigate", headers=auth).raise_for_status().json()
            print(f"  {s.key:<28} -> {inv['workflow_status']}")
    print(f"\nSigned up {a.email} / {password}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
