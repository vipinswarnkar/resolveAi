from fastapi import APIRouter, Response, status
from sqlalchemy import text

from app.api.deps import DbSession
from app.core.config import get_settings

router = APIRouter(tags=["Health"])


def _redis_ok(url: str) -> bool:
    try:
        import redis

        return bool(redis.Redis.from_url(url, socket_connect_timeout=2, socket_timeout=2).ping())
    except Exception:  # noqa: BLE001 - any failure means the queue is not usable
        return False


def _health_body(db: DbSession) -> dict:
    s = get_settings()
    db_ok = True
    try:
        db.execute(text("SELECT 1"))
    except Exception:
        db_ok = False
    queue = "not_used"
    if s.task_runner == "celery":
        queue = "up" if _redis_ok(s.redis_url) else "down"
    healthy = db_ok and queue != "down"
    return {
        "status": "ok" if healthy else "degraded",
        "database": "up" if db_ok else "down",
        "queue": queue,
        "mock_mode": s.mock_mode,
        "environment": s.app_env,
    }


@router.get("/health", summary="Liveness and database check (always HTTP 200; read the body)")
def health(db: DbSession) -> dict:
    return _health_body(db)


@router.get("/health/ready", summary="Readiness: HTTP 503 when the database or queue is down")
def ready(db: DbSession, response: Response) -> dict:
    body = _health_body(db)
    if body["status"] != "ok":
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return body
