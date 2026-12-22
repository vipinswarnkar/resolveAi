import json
import logging
import re
from datetime import datetime, timezone

from app.core import context

_SENSITIVE = re.compile(
    r"(password|passwd|secret|token|authorization|api[_-]?key)(\s*[=:]\s*)([^\s,;&]+)",
    re.IGNORECASE,
)


def redact(text: str) -> str:
    return _SENSITIVE.sub(r"\1\2[REDACTED]", text)


class RedactingFilter(logging.Filter):
    """Masks obvious secrets if they ever reach a log message."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:  # pragma: no cover - defensive
            return True
        redacted = redact(msg)
        if redacted != msg:
            record.msg = redacted
            record.args = ()
        return True


_factory_installed = False


def _install_record_factory() -> None:
    """Stamp the request/investigation/execution identifiers on every record at creation, so every handler (ours, a test's
    capture handler, a vendor's) sees them. Installed once."""
    global _factory_installed
    if _factory_installed:
        return
    previous = logging.getLogRecordFactory()

    def factory(*args, **kwargs):  # type: ignore[no-untyped-def]
        record = previous(*args, **kwargs)
        record.request_id = context.request_id_var.get()
        record.investigation_id = context.investigation_id_var.get()
        record.execution_id = context.execution_id_var.get()
        record.agent = context.agent_var.get()
        return record

    logging.setLogRecordFactory(factory)
    _factory_installed = True


class JsonFormatter(logging.Formatter):
    """One JSON object per line. Exceptions are reduced to type and a redacted, truncated message (no traceback, which can
    quote user data), and only identifiers are added as context."""

    def format(self, record: logging.LogRecord) -> str:
        out: dict[str, object] = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key in ("request_id", "investigation_id", "execution_id", "agent"):
            val = getattr(record, key, None)
            if val and val != "-":
                out[key] = val
        if record.exc_info and record.exc_info[0] is not None:
            out["exc_type"] = record.exc_info[0].__name__
            out["exc_message"] = redact(str(record.exc_info[1]))[:300]
        return json.dumps(out, ensure_ascii=False, default=str)


class TextFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        base = super().format(record)
        ids = [f"{k}={getattr(record, k)}" for k in ("request_id", "investigation_id", "execution_id", "agent")
               if getattr(record, k, None) not in (None, "-")]
        return f"{base} [{' '.join(ids)}]" if ids else base


def configure_logging(level: str = "INFO", fmt: str = "text") -> None:
    _install_record_factory()
    root = logging.getLogger()
    root.setLevel(level.upper())
    formatter: logging.Formatter = (
        JsonFormatter() if fmt == "json"
        else TextFormatter("%(asctime)s %(levelname)s %(name)s :: %(message)s")
    )
    handler = next((h for h in root.handlers if getattr(h, "_resolveai", False)), None)
    if handler is None:
        handler = logging.StreamHandler()
        handler.addFilter(RedactingFilter())
        handler._resolveai = True  # type: ignore[attr-defined]
        root.addHandler(handler)
    handler.setFormatter(formatter)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
    quiet_sdk_loggers()


# HTTP and vendor-SDK loggers print full request bodies at DEBUG, which here means the user's complaint text and
# evidence. They are pinned to WARNING no matter what LOG_LEVEL is. Our own `resolveai.*` loggers carry the useful,
# content-free facts (provider, model, tokens, latency, status, request id).
SDK_LOGGERS = ("anthropic", "openai", "httpx", "httpx2", "httpcore")


def quiet_sdk_loggers() -> None:
    for name in SDK_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
