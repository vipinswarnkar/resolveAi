import os
import shutil
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="resolveai-test-"))
os.environ.update(
    APP_ENV="test",
    MOCK_MODE="true",
    # Set TEST_DATABASE_URL=postgresql+psycopg://... to run the suite against PostgreSQL.
    DATABASE_URL=os.environ.get("TEST_DATABASE_URL") or f"sqlite:///{_TMP / 'test.db'}",
    STORAGE_DIR=str(_TMP / "storage"),
    CHECKPOINT_BACKEND=os.environ.get("TEST_CHECKPOINT_BACKEND", "sqlite"),
    CHECKPOINT_SQLITE_PATH=str(_TMP / "storage" / "checkpoints.sqlite"),
    TASK_RUNNER="inline",
    JWT_SECRET_KEY="test-secret-key-not-for-production-use-0123456789",
    RATE_LIMIT_PER_MINUTE="1000",
    MAX_UPLOAD_MB="1",
    LOG_LEVEL="WARNING",
)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.rate_limit import limiter  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import engine  # noqa: E402
from app.integrations import factory  # noqa: E402
from app.main import app  # noqa: E402
import app.models as _models  # noqa: E402,F401

API = "/api/v1"


@pytest.fixture(autouse=True)
def _clean():
    from app.workflows import nodes
    from app.workflows.checkpointer import reset_workflow_runtime

    reset_workflow_runtime()
    nodes.RETRY_DELAY_SECONDS = 0
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    limiter.reset()
    factory.clear_overrides()
    storage = _TMP / "storage"
    shutil.rmtree(storage, ignore_errors=True)
    storage.mkdir(parents=True, exist_ok=True)
    yield


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def register(client: TestClient, email: str = "asha@example.com", name: str = "Asha Rao") -> dict:
    r = client.post(f"{API}/auth/register",
                    json={"name": name, "email": email, "password": "Passw0rd!x"})
    assert r.status_code == 201, r.text
    return r.json()


def headers_for(data: dict) -> dict:
    return {"Authorization": f"Bearer {data['tokens']['access_token']}"}


@pytest.fixture
def auth(client):
    return headers_for(register(client))


@pytest.fixture
def other_auth(client):
    return headers_for(register(client, "ravi@example.com", "Ravi K"))


COMPLAINT = {
    "title": "Refund refused for defective headphones",
    "description": (
        "I bought wireless headphones that stopped working within 5 days. The company refused "
        "to refund me even though the product is defective and I returned it within the window."
    ),
    "company_name": "Acme Electronics Pvt Ltd",
    "product_or_service": "Wireless headphones",
    "order_reference": "OD123456789",
    "category": "defective_product",
    "transaction_amount": "4999.00",
    "transaction_date": "2025-01-15",
    "desired_resolution": "Full refund of Rs 4,999",
}


@pytest.fixture
def complaint(client, auth):
    r = client.post(f"{API}/complaints", json=COMPLAINT, headers=auth)
    assert r.status_code == 201, r.text
    return r.json()
