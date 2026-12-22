"""Per-request context (request id, client address) shared by logging, auditing and rate limiting."""

from contextvars import ContextVar

request_id_var: ContextVar[str] = ContextVar("request_id", default="-")
client_ip_var: ContextVar[str | None] = ContextVar("client_ip", default=None)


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
