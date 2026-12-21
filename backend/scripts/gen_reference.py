"""Regenerate the machine-derived reference sections of the docs.

    python scripts/gen_reference.py          # rewrite docs/API_DOCUMENTATION.md and docs/DATABASE_SCHEMA.md
    python scripts/gen_reference.py --check  # exit 1 if they are out of date (used in CI)

Only the text between the BEGIN/END GENERATED markers is replaced; the rest of each file is hand-written.
"""

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("MOCK_MODE", "true")

from sqlalchemy import Enum as SAEnum  # noqa: E402

import app.models  # noqa: E402,F401  (registers every table)
from app.db.base import Base  # noqa: E402
from app.main import app  # noqa: E402

DOCS = ROOT.parent / "docs"
BEGIN, END = "<!-- BEGIN GENERATED -->", "<!-- END GENERATED -->"


def _ref(schema: dict | None) -> str:
    if not schema:
        return ""
    if "$ref" in schema:
        return schema["$ref"].split("/")[-1]
    if "anyOf" in schema:
        parts = [_ref(s) for s in schema["anyOf"] if s.get("type") != "null"]
        return " or ".join(p for p in parts if p)
    if schema.get("type") == "array":
        return f"{_ref(schema.get('items'))}[]"
    return schema.get("type", "")


def api_section() -> str:
    spec = app.openapi()
    rows = ["| Method | Path | Auth | Request | Response | Summary |", "|---|---|---|---|---|---|"]
    for path, ops in spec["paths"].items():
        for method, op in ops.items():
            body = op.get("requestBody", {}).get("content", {})
            req = ", ".join(sorted({_ref(v.get("schema")) or k for k, v in body.items()})) or "-"
            ok = next((c for c in ("200", "201", "202", "204") if c in op["responses"]), None)
            resp_body = op["responses"].get(ok, {}).get("content", {}).get("application/json", {}).get("schema") if ok else None
            resp = _ref(resp_body) or ("none" if ok == "204" else "file" if ok else "-")
            query = [p["name"] for p in op.get("parameters", []) if p["in"] == "query"]
            summary = op.get("summary", "") + (f" (query: {', '.join(query)})" if query else "")
            rows.append(f"| {method.upper()} | `{path}` | {'Bearer JWT' if op.get('security') else 'public'} "
                        f"| {req} | {ok or ''} {resp} | {summary} |")
    return "\n".join(rows)


def schema_section() -> str:
    out = []
    for table in sorted(Base.metadata.sorted_tables, key=lambda t: t.name):
        out += [f"### `{table.name}`", "", "| Column | Type | Null | Notes |", "|---|---|---|---|"]
        for col in table.columns:
            notes = []
            if col.primary_key:
                notes.append("PK")
            for fk in col.foreign_keys:
                ondelete = f", ON DELETE {fk.ondelete}" if fk.ondelete else ""
                notes.append(f"FK -> `{fk.column.table.name}.{fk.column.name}`{ondelete}")
            if col.unique:
                notes.append("unique")
            if col.index:
                notes.append("indexed")
            if isinstance(col.type, SAEnum):
                notes.append("enum: " + ", ".join(col.type.enums))
            out.append(f"| `{col.name}` | {str(col.type)} | {'yes' if col.nullable else 'no'} | {'; '.join(notes)} |")
        extra = [f"`{c.name}`" if c.name else "unnamed" for c in table.constraints
                 if c.__class__.__name__ == "UniqueConstraint" and len(c.columns) > 1]
        if extra:
            out += ["", "Composite unique constraints: " + ", ".join(extra) + "."]
        out.append("")
    return "\n".join(out).rstrip()


def render(path: Path, body: str) -> str:
    text = path.read_text()
    if BEGIN not in text or END not in text:
        raise SystemExit(f"{path} is missing the generated-section markers")
    return re.sub(f"{re.escape(BEGIN)}.*?{re.escape(END)}", lambda _: f"{BEGIN}\n{body}\n{END}", text, flags=re.S)


def main() -> int:
    check = "--check" in sys.argv
    stale = []
    for name, body in (("API_DOCUMENTATION.md", api_section()), ("DATABASE_SCHEMA.md", schema_section())):
        path = DOCS / name
        new = render(path, body)
        if new != path.read_text():
            stale.append(name)
            if not check:
                path.write_text(new)
    if check and stale:
        print("Out of date: " + ", ".join(stale) + ". Run: python backend/scripts/gen_reference.py", file=sys.stderr)
        return 1
    print("up to date" if not stale else "updated: " + ", ".join(stale))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
