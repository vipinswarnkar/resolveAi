"""Record the frontend-only demo's fixtures by running the showcase scenarios through the REAL mock-mode backend.

    cd backend && python scripts/record_demo_fixtures.py ../frontend/src/demo/fixtures

For each scenario it creates a complaint, uploads the sample evidence, runs the full eight-agent workflow, takes the responses at
the "awaiting approval" stage, approves the draft, and takes the responses after the filing agent has run. The result is plain
JSON that the browser replays (src/demo/engine.ts). Runs in-process against a throwaway SQLite database; no network, no keys.
Re-run it whenever the agents, rules or response schemas change, and commit the output.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_tmp = tempfile.mkdtemp(prefix="resolveai-record-")
os.environ.update(
    MOCK_MODE="true", TASK_RUNNER="inline", APP_ENV="test", DEMO_MODE="false",
    DATABASE_URL=f"sqlite:///{_tmp}/rec.db", STORAGE_DIR=f"{_tmp}/files", CHECKPOINT_SQLITE_PATH=f"{_tmp}/ck.sqlite",
    JWT_SECRET_KEY="record-only-secret-0123456789-0123456789-abcd", RATE_LIMIT_PER_MINUTE="100000", LOG_LEVEL="ERROR",
)

from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.demo.showcase_scenarios import SHOWCASE  # noqa: E402
from app.main import app  # noqa: E402

API = "/api/v1"


def main(out_dir: Path) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    command.upgrade(Config(str(ROOT / "alembic.ini")), "head")
    index = []
    with TestClient(app) as c:
        reg = c.post(f"{API}/auth/register", json={"name": "Demo Visitor", "email": "recorder@example.com", "password": "Recorder-pass-123x"})
        reg.raise_for_status()
        h = {"Authorization": "Bearer " + reg.json()["tokens"]["access_token"]}
        user = c.get(f"{API}/auth/me", headers=h).json()

        def get(path: str, **kw):
            r = c.get(f"{API}{path}", headers=h, **kw)
            return r.json() if r.status_code == 200 else None

        for s in SHOWCASE:
            payload = s.payload()
            complaint = c.post(f"{API}/complaints", json=payload, headers=h).raise_for_status().json()
            cid = complaint["id"]
            evidence, details, files = [], [], []
            for ev in s.evidence_files():
                e = c.post(f"{API}/complaints/{cid}/evidence", headers=h, data={"category": ev.category},
                           files={"file": (ev.filename, ev.text.encode(), "text/plain")}).raise_for_status().json()
                evidence.append(e)
                details.append(get(f"/evidence/{e['id']}"))
                files.append({"evidence_id": e["id"], "filename": ev.filename, "text": ev.text})
            c.post(f"{API}/complaints/{cid}/investigate", headers=h).raise_for_status()
            investigated = {
                "complaint": get(f"/complaints/{cid}"),
                "investigation": get(f"/complaints/{cid}/investigation"),
                "events": get(f"/complaints/{cid}/investigation/events", params={"after": 0}),
                "draft": get(f"/complaints/{cid}/draft"),
                "drafts": get(f"/complaints/{cid}/drafts"),
                "tracker": get(f"/complaints/{cid}/tracker"),
                "timeline": get(f"/complaints/{cid}/timeline"),
                "submission": get(f"/complaints/{cid}/submission"),
            }
            assert investigated["investigation"]["workflow_status"] == "awaiting_approval", investigated["investigation"]["workflow_status"]
            draft_id = investigated["draft"]["id"]
            approval = c.post(f"{API}/complaints/{cid}/approve-draft", headers=h, json={"draft_id": draft_id}).raise_for_status().json()
            approved = {
                "approval": approval,
                "complaint": get(f"/complaints/{cid}"),
                "investigation": get(f"/complaints/{cid}/investigation"),
                "events": get(f"/complaints/{cid}/investigation/events", params={"after": 0}),
                "draft": get(f"/complaints/{cid}/draft"),
                "drafts": get(f"/complaints/{cid}/drafts"),
                "tracker": get(f"/complaints/{cid}/tracker"),
                "timeline": get(f"/complaints/{cid}/timeline"),
                "submission": get(f"/complaints/{cid}/submission"),
            }
            # Every draft type, so "regenerate" in the browser can offer the same choices as the real app.
            alt_drafts = {}
            for dt in ("company_complaint", "nch_grievance", "escalation_letter", "follow_up", "commission_prep"):
                r = c.post(f"{API}/complaints/{cid}/draft", headers=h, json={"draft_type": dt})
                if r.status_code in (200, 201):
                    alt_drafts[dt] = r.json()
                else:
                    print(f"    note: {s.key} {dt} -> HTTP {r.status_code}")
            fixture = {
                "key": s.key, "title": s.title, "recorded_on": date.today().isoformat(), "expected_channel": s.expected_channel,
                "payload": payload, "files": files, "user": user,
                "created": complaint, "evidence": evidence, "evidence_detail": details,
                "investigated": investigated, "approved": approved, "alt_drafts": alt_drafts,
            }
            (out_dir / f"{s.key}.json").write_text(json.dumps(fixture, indent=1, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")
            channel = (investigated["investigation"].get("eligibility_result") or {}).get("recommended_channel")
            ok = "ok" if channel == s.expected_channel else f"DIFFERS from expected {s.expected_channel}"
            print(f"  {s.key:<30} channel={channel:<16} {ok}  status={approved['investigation']['workflow_status']}")
            index.append({"key": s.key, "title": s.title, "category": payload["category"], "company": payload["company_name"]})
        (out_dir / "index.json").write_text(json.dumps(index, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(Path(sys.argv[1] if len(sys.argv) > 1 else "../frontend/src/demo/fixtures")))
