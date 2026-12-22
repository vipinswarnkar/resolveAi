"""Per-request context (request id, client address) shared by logging, auditing and rate limiting."""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")
client_ip_var: ContextVar[str | None] = ContextVar("client_ip", default=None)


investigation_id_var: ContextVar[str | None] = ContextVar("investigation_id", default=None)
execution_id_var: ContextVar[str | None] = ContextVar("execution_id", default=None)
agent_var: ContextVar[str | None] = ContextVar("agent", default=None)


@contextmanager
def bind(*, investigation_id: str | None = None, execution_id: str | None = None, agent: str | None = None) -> Iterator[None]:
    """Attach workflow identifiers to every log line (and provider-call record) emitted inside the block."""
    tokens = []
    for var, val in ((investigation_id_var, investigation_id), (execution_id_var, execution_id), (agent_var, agent)):
        if val is not None:
            tokens.append((var, var.set(val)))
    try:
        yield
    finally:
        for var, tok in reversed(tokens):
            var.reset(tok)


def get_request_id() -> str:
    return request_id_var.get()


def get_client_ip() -> str | None:
    return client_ip_var.get()


def mask_ip(ip: str | None) -> str | None:
    """Keep audit rows useful without storing a full address: IPv4 loses the last octet, IPv6 keeps the first 48 bits."""
    if not ip:
        return None
    if ":" in ip:
        parts = ip.split(":")
        return ":".join(parts[:3]) + "::"
    parts = ip.split(".")
    return ".".join(parts[:3] + ["0"]) if len(parts) == 4 else None
