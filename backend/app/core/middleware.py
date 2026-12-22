"""Request id, client address and security response headers, as one pure-ASGI middleware.

Pure ASGI (not ``BaseHTTPMiddleware``) so streaming and file responses are untouched and context variables propagate.
"""

import logging
import re
import time
import uuid

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import get_settings
from app.core.context import client_ip_var, request_id_var
from app.observability.metrics import metrics

access_log = logging.getLogger("resolveai.access")

_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
_DOC_PATHS = ("/docs", "/redoc", "/openapi.json")

# The API serves JSON and file downloads only, never HTML: nothing may load, frame or script from it.
API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"


def resolve_client_ip(scope: Scope, headers: Headers, hops: int) -> str | None:
    """The peer address, or with ``hops`` trusted proxies the address those proxies saw.

    X-Forwarded-For is client-controlled on its left side, so it is read from the right: with N trusted proxies the
    client is the Nth entry from the end. With 0 trusted proxies the header is ignored entirely.
    """
    peer = scope["client"][0] if scope.get("client") else None
    if hops <= 0:
        return peer
    parts = [p.strip() for p in headers.get("x-forwarded-for", "").split(",") if p.strip()]
    if len(parts) >= hops:
        return parts[-hops]
    return peer


class SecurityMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        s = get_settings()
        headers = Headers(scope=scope)
        inbound = headers.get("x-request-id", "")
        rid = inbound if _REQUEST_ID.match(inbound) else uuid.uuid4().hex
        t1 = request_id_var.set(rid)
        t2 = client_ip_var.set(resolve_client_ip(scope, headers, s.trusted_proxy_hops))
        path = scope.get("path", "")
        is_doc = path in _DOC_PATHS
        started = time.monotonic()
        status_code = 500

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code
            if message["type"] == "http.response.start":
                status_code = message["status"]
                h = MutableHeaders(scope=message)
                h["X-Request-ID"] = rid
                h["X-Content-Type-Options"] = "nosniff"
                h["X-Frame-Options"] = "DENY"
                h["Referrer-Policy"] = "no-referrer"
                h["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=()"
                if not is_doc:
                    h["Content-Security-Policy"] = API_CSP
                if path.startswith(s.api_v1_prefix) and "cache-control" not in h:
                    h["Cache-Control"] = "no-store"  # responses hold one user's private data
                if s.is_production:
                    h["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            ms = int((time.monotonic() - started) * 1000)
            # Route *template* (e.g. /complaints/{id}), never the raw path or query string: bounded label space, no ids.
            route = getattr(scope.get("route"), "path", None) or "unmatched"
            metrics.http_request(scope.get("method", "?"), route, status_code, ms)
            if path != "/health":  # probes would drown everything else
                access_log.info("request method=%s route=%s status=%d ms=%d", scope.get("method"), route, status_code, ms)
            request_id_var.reset(t1)
            client_ip_var.reset(t2)
