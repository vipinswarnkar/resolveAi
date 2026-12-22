from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings


def make_engine(url: str | None = None) -> Engine:
    url = url or get_settings().database_url
    if url.startswith("sqlite"):
        kwargs: dict = {"connect_args": {"check_same_thread": False}}
        if ":memory:" in url or url in ("sqlite://", "sqlite:///"):
            kwargs["poolclass"] = StaticPool
        engine = create_engine(url, **kwargs)

        @event.listens_for(engine, "connect")
        def _fk_pragma(dbapi_conn, _):  # enforce FK cascades on SQLite like Postgres
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

        return engine
    cfg = get_settings()
    return create_engine(
        url, pool_pre_ping=True,                       # a connection closed by a suspended serverless database is replaced, not reported as an error
        pool_size=cfg.db_pool_size, max_overflow=cfg.db_max_overflow, pool_recycle=cfg.db_pool_recycle_seconds,
        # prepare_threshold=None: no server-side prepared statements, so a transaction-mode pooler (Neon's -pooler
        # endpoint, PgBouncer) works as well as a direct connection
        connect_args={"connect_timeout": cfg.db_connect_timeout_seconds, "prepare_threshold": None})


engine = make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    """Standalone session for background workers (outside request scope)."""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
