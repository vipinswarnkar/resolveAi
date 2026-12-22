"""Gate for the live suite.

Nothing here runs unless RESOLVEAI_LIVE_TESTS=1, and each test additionally needs its own credentials.
The environment is NOT forced into MOCK_MODE: these tests build the real adapters directly from Settings.
"""

import os

import pytest

from app.core.config import Settings, get_settings

OPT_IN = "RESOLVEAI_LIVE_TESTS"


def pytest_collection_modifyitems(config, items):
    if os.environ.get(OPT_IN) == "1":
        return
    skip = pytest.mark.skip(reason=f"live provider tests are opt-in: set {OPT_IN}=1 (they call real, partly paid, services)")
    for item in items:
        item.add_marker(skip)


@pytest.fixture(scope="session")
def settings() -> Settings:
    get_settings.cache_clear()
    # Real adapters, small outputs: the tests never need a long answer.
    return get_settings().model_copy(update={"mock_mode": False, "llm_max_tokens": 300, "log_level": "WARNING"})


def require(**named_values) -> None:
    """Skip, naming exactly what is missing, unless every given setting is non-empty."""
    missing = [name for name, value in named_values.items() if not value]
    if missing:
        pytest.skip("missing credentials/config: " + ", ".join(missing))
