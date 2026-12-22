"""Verify the audit log's hash chain. Exit 0 = intact, 1 = broken. Prints the head hash: store it somewhere the
database operator cannot edit (a ticket, a separate log sink) to also detect truncation of the newest rows.

    python scripts/verify_audit_chain.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.audit_chain import verify  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402


def main() -> int:
    with SessionLocal() as db:
        r = verify(db)
    print(f"checked={r.checked} head={r.head}")
    if r.ok:
        print("OK: the audit chain is intact")
        return 0
    print(f"BROKEN at seq {r.first_bad_seq}: {r.problem}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
