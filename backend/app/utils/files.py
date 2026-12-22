"""Upload validation helpers: extension allow-list, magic-byte sniffing, safe filenames."""

import re
import unicodedata
from pathlib import PurePath

from app.core.errors import ValidationAppError

ALLOWED = {
    ".pdf": ("application/pdf", "pdf"),
    ".png": ("image/png", "image"),
    ".jpg": ("image/jpeg", "image"),
    ".jpeg": ("image/jpeg", "image"),
    ".webp": ("image/webp", "image"),
    ".txt": ("text/plain", "text"),
    ".csv": ("text/csv", "text"),
    ".eml": ("message/rfc822", "email"),
    ".html": ("text/html", "html"),  # a saved order-confirmation page or e-mail; read as text, never rendered
    ".htm": ("text/html", "html"),
}


def safe_filename(name: str) -> str:
    """Strip any path, control characters and unsafe symbols; never returns an empty name."""
    base = PurePath((name or "").replace("\\", "/")).name
    base = unicodedata.normalize("NFKC", base)
    base = re.sub(r"[\x00-\x1f\x7f]", "", base)
    base = re.sub(r"[^\w.\- ]", "_", base, flags=re.UNICODE).strip(" .")
    if not base:
        base = "upload"
    stem, dot, ext = base.rpartition(".")
    if dot and stem:
        return f"{stem[:100]}.{ext[:10]}"
    return base[:110]


def _is_text(data: bytes) -> bool:
    if b"\x00" in data[:4096]:
        return False
    try:
        data[:200_000].decode("utf-8")
        return True
    except UnicodeDecodeError:
        try:
            data[:200_000].decode("cp1252")
            return True
        except UnicodeDecodeError:
            return False


def sniff_and_validate(filename: str, data: bytes) -> tuple[str, str, str]:
    """Return (extension, mime_type, kind). Raises ValidationAppError for anything suspicious.

    The client-declared Content-Type is never trusted: content is sniffed.
    """
    if not data:
        raise ValidationAppError("The uploaded file is empty")
    ext = PurePath(filename).suffix.lower()
    if ext not in ALLOWED:
        raise ValidationAppError(
            f"File type '{ext or 'unknown'}' is not allowed. Allowed: "
            + ", ".join(sorted(ALLOWED))
        )
    mime, kind = ALLOWED[ext]
    head = data[:16]
    ok = True
    if kind == "pdf":
        ok = data[:1024].lstrip().startswith(b"%PDF-")
    elif ext == ".png":
        ok = head.startswith(b"\x89PNG\r\n\x1a\n")
    elif ext in (".jpg", ".jpeg"):
        ok = head.startswith(b"\xff\xd8\xff")
    elif ext == ".webp":
        ok = head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    else:  # text / csv / eml
        ok = _is_text(data)
    if not ok:
        raise ValidationAppError("File content does not match its extension")
    return ext, mime, kind
