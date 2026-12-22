"""The opt-in live provider suite (tests_live/) must be impossible to run by accident, and its helpers must be correct.

These tests make no network calls. They run the live suite in a subprocess with a scrubbed environment and assert that
it makes none either, because every test skips.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
LIVE = BACKEND / "tests_live"

KEY_VARS = ("ANTHROPIC_API_KEY", "QWEN_API_KEY", "TAVILY_API_KEY", "GOOGLE_SEARCH_API_KEY", "OCR_API_KEY",
            "EMBEDDING_API_KEY", "RESEND_API_KEY", "LANGSMITH_API_KEY", "SMTP_PASSWORD", "QDRANT_URL",
            "CLAMAV_HOST", "LIVE_TEST_EMAIL_TO")


def _run_live(extra_env: dict[str, str]) -> subprocess.CompletedProcess:
    # Scrubbed on purpose: no inherited keys, and a HOME without any .env, so the result does not depend on the machine.
    env = {"PATH": os.environ["PATH"], "HOME": "/nonexistent", **extra_env}
    return subprocess.run([sys.executable, "-m", "pytest", "tests_live", "-q", "-rs", "-p", "no:cacheprovider"],
                          cwd=BACKEND, env=env, capture_output=True, text=True, timeout=120)


def test_without_opt_in_every_live_test_is_skipped():
    r = _run_live({})
    assert r.returncode == 0, r.stdout + r.stderr
    assert "passed" not in r.stdout and "failed" not in r.stdout and "error" not in r.stdout.lower()
    assert "skipped" in r.stdout and "RESOLVEAI_LIVE_TESTS=1" in r.stdout


def test_opt_in_without_credentials_still_skips_and_names_what_is_missing():
    r = _run_live({"RESOLVEAI_LIVE_TESTS": "1"})
    assert r.returncode == 0, r.stdout + r.stderr
    assert "passed" not in r.stdout and "failed" not in r.stdout
    for needed in ("ANTHROPIC_API_KEY", "QWEN_API_KEY", "TAVILY_API_KEY", "OCR_API_KEY", "EMBEDDING_API_KEY",
                   "QDRANT_URL", "LIVE_TEST_EMAIL_TO", "CLAMAV_HOST"):
        assert needed in r.stdout, f"skip reason should name {needed}"


def test_default_pytest_run_never_collects_the_live_suite():
    cfg = (BACKEND / "pyproject.toml").read_text()
    assert re.search(r'testpaths\s*=\s*\["tests"\]', cfg)
    assert not (BACKEND / "tests" / "test_llm_live.py").exists()


def test_live_workflow_is_manual_only_and_uses_a_protected_environment():
    wf = yaml.safe_load((REPO / ".github" / "workflows" / "live-providers.yml").read_text())
    triggers = wf.get("on", wf.get(True))  # YAML 1.1 parses a bare `on` key as boolean True
    assert set(triggers) == {"workflow_dispatch"}, "paid provider calls must never run on push, PR or a schedule"
    jobs = wf["jobs"]
    assert jobs and all(j.get("environment") == "live-providers" for j in jobs.values())
    assert wf.get("permissions") == {"contents": "read"}


@pytest.mark.parametrize("path", [p for p in sorted(LIVE.rglob("*")) if p.suffix in {".py", ".md"}], ids=lambda p: p.name)
def test_no_credential_literals_in_the_live_suite(path):
    text = path.read_text()
    assert not re.search(r"sk-[A-Za-z0-9_-]{16,}|tvly-[A-Za-z0-9]{8,}|AIza[0-9A-Za-z_-]{20,}|re_[A-Za-z0-9]{16,}", text)
    # Credentials are read from the environment only: no assignment of a literal to a *_KEY/PASSWORD name.
    assert not re.search(r"(API_KEY|PASSWORD|SECRET)\s*=\s*[\"'][^\"']+[\"']", text)


def test_helpers_are_correct():
    from tests_live.helpers import cosine, render_text_png, squash

    assert cosine([1, 0], [1, 0]) == pytest.approx(1.0)
    assert cosine([1, 0], [0, 1]) == pytest.approx(0.0)
    assert cosine([1, 0], [1, 1]) == pytest.approx(0.7071, abs=1e-3)
    with pytest.raises(ValueError):
        cosine([0, 0], [1, 1])
    assert squash("Order  4821\nTotal") == "order4821total"
    png = render_text_png("Order 4821")
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) > 1000
    blank = render_text_png("")
    assert blank[:8] == b"\x89PNG\r\n\x1a\n" and len(blank) < len(png)
