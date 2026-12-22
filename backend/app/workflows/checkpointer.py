import sqlite3
import threading
from pathlib import Path

from app.core.config import get_settings
from app.core.errors import ProviderConfigurationError

_lock = threading.Lock()
_checkpointer = None
_conn: sqlite3.Connection | None = None
_pool = None
_graph = None


def get_checkpointer():
    global _checkpointer, _conn, _pool
    with _lock:
        if _checkpointer is not None:
            return _checkpointer
        s = get_settings()
        backend = s.checkpoint_backend
        if backend == "memory":
            from langgraph.checkpoint.memory import InMemorySaver
            _checkpointer = InMemorySaver()
        elif backend == "sqlite":
            from langgraph.checkpoint.sqlite import SqliteSaver
            path = Path(s.checkpoint_sqlite_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            _conn = sqlite3.connect(str(path), check_same_thread=False)
            _checkpointer = SqliteSaver(_conn)
        elif backend == "postgres":
            try:
                from langgraph.checkpoint.postgres import PostgresSaver
                from psycopg_pool import ConnectionPool
            except ImportError as exc:
                raise ProviderConfigurationError(
                    "CHECKPOINT_BACKEND=postgres needs: pip install langgraph-checkpoint-postgres "
                    "'psycopg[binary,pool]'") from exc
            conninfo = s.database_url.replace("postgresql+psycopg://", "postgresql://")
            pool = ConnectionPool(
                conninfo=conninfo, min_size=1, max_size=max(1, s.checkpoint_pool_max), open=True,
                max_idle=240, check=ConnectionPool.check_connection,       # drop idle connections before a serverless database does
                kwargs={"autocommit": True, "prepare_threshold": 0, "connect_timeout": s.db_connect_timeout_seconds})
            _pool = pool
            _checkpointer = PostgresSaver(pool)
            # setup() runs CREATE INDEX CONCURRENTLY, which waits for every older open transaction in
            # the database. It must therefore run at startup (see init_workflow_runtime), never from
            # inside a request that already holds a transaction - that would deadlock.
            _checkpointer.setup()
        else:
            raise ProviderConfigurationError(f"Unknown CHECKPOINT_BACKEND '{backend}'")
        return _checkpointer


def get_graph():
    global _graph
    from app.workflows.graph import build_graph
    with _lock:
        if _graph is not None:
            return _graph
    cp = get_checkpointer()
    with _lock:
        if _graph is None:
            _graph = build_graph(cp)
        return _graph


def reset_workflow_runtime() -> None:
    """Drop cached graph/checkpointer (tests, config changes)."""
    global _checkpointer, _conn, _pool, _graph
    with _lock:
        if _pool is not None:
            try:
                _pool.close()
            except Exception:  # noqa: BLE001 - best effort during teardown
                pass
        if _conn is not None:
            try:
                _conn.close()
            except sqlite3.Error:
                pass
        _checkpointer, _conn, _pool, _graph = None, None, None, None


def init_workflow_runtime() -> None:
    """Build the checkpointer and compiled graph once, up front.

    Called from the API lifespan and from each Celery worker process so the (Postgres) checkpoint
    schema is created before any request or task opens a database transaction.
    """
    get_graph()
