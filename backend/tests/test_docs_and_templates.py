"""Guards that keep configuration templates and generated docs honest."""
import re
import subprocess
import sys
from pathlib import Path

from app.core.config import Settings

ROOT = Path(__file__).resolve().parents[2]
FIELDS = {n.upper() for n in Settings.model_fields}
# variables read by compose / scripts / the frontend build rather than by Settings
NON_SETTINGS = {"POSTGRES_PASSWORD", "FRONTEND_BIND", "FRONTEND_PORT", "VITE_API_BASE_URL", "INSTALL_TESSERACT", "TESSERACT_LANGS",
                "COMPOSE_FILES", "RESOLVEAI_LIVE_TESTS", "LIVE_TEST_EMAIL_TO", "POSTGRES_USER", "POSTGRES_DB", "BACKEND_PORT"}


def _names(path: Path) -> set[str]:
    out = set()
    for line in path.read_text().splitlines():
        m = re.match(r"^\s*#?\s*([A-Z][A-Z0-9_]+)=", line)
        if m:
            out.add(m.group(1))
    return out


def test_env_templates_only_use_known_variables():
    for name in (".env.example", ".env.production.example"):
        unknown = _names(ROOT / name) - FIELDS - NON_SETTINGS
        assert not unknown, f"{name} mentions variables that do not exist: {sorted(unknown)}"


def test_generated_env_reference_is_current():
    r = subprocess.run([sys.executable, str(ROOT / "backend/scripts/gen_env_docs.py"), "--check"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_every_setting_is_in_the_env_reference():
    text = (ROOT / "docs/ENVIRONMENT_VARIABLES.md").read_text()
    missing = [n for n in FIELDS if f"`{n}`" not in text]
    assert not missing, missing
