import logging
import re

_SENSITIVE = re.compile(
    r"(password|passwd|secret|token|authorization|api[_-]?key)(\s*[=:]\s*)([^\s,;&]+)",
    re.IGNORECASE,
)


class RedactingFilter(logging.Filter):
    """Masks obvious secrets if they ever reach a log message."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:  # pragma: no cover - defensive
            return True
        redacted = _SENSITIVE.sub(r"\1\2[REDACTED]", msg)
        if redacted != msg:
            record.msg = redacted
            record.args = ()
        return True


def configure_logging(level: str = "INFO") -> None:
    root = logging.getLogger()
    root.setLevel(level.upper())
    if not any(getattr(h, "_resolveai", False) for h in root.handlers):
        handler = logging.StreamHandler()
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s :: %(message)s")
        )
        handler.addFilter(RedactingFilter())
        handler._resolveai = True  # type: ignore[attr-defined]
        root.addHandler(handler)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.WARNING)
    quiet_sdk_loggers()


# HTTP and vendor-SDK loggers print full request bodies at DEBUG, which here means the user's complaint text and
# evidence. They are pinned to WARNING no matter what LOG_LEVEL is. Our own `resolveai.*` loggers carry the useful,
# content-free facts (provider, model, tokens, latency, status, request id).
SDK_LOGGERS = ("anthropic", "openai", "httpx", "httpx2", "httpcore")


def quiet_sdk_loggers() -> None:
    for name in SDK_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
