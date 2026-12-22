"""Download the official documents listed in a sources file and draft a manifest (needs outbound HTTPS to gov.in/nic.in).

    python scripts/fetch_sources.py ../knowledge/sources.json --out ../knowledge/files [--allow-host example.gov.in]

Writes the files, ``fetch_report.json`` (SHA-256 of every file) and ``manifest.draft.json``. The draft leaves
``last_verified_date`` and ``verified_by`` empty on purpose: open each file, compare it with the issuing body's site, then
fill them in and save the result as ``manifest.json``. See knowledge/README.md.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.errors import AppError  # noqa: E402
from app.rag.fetch import DEFAULT_ALLOWED, fetch_all, load_sources  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("sources", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--allow-host", action="append", default=[], help="extra allowed host suffix (still https only)")
    args = ap.parse_args()
    try:
        report = fetch_all(load_sources(args.sources), args.out, allowed=(*DEFAULT_ALLOWED, *args.allow_host))
    except AppError as exc:
        print(f"error: {exc.message}", file=sys.stderr)
        return 1
    for r in report.results:
        print(f"{'ok  ' if r.ok else 'FAIL'} {r.doc_id}: " + (f"{r.file} sha256={r.sha256[:16]}…" if r.ok else r.error))
    print("Next: compare each file with the official site, fill last_verified_date/verified_by, save as manifest.json.")
    return 1 if report.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
