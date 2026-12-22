"""Cheap static check for active content in PDFs. This is a flag, not a scan: absence proves nothing."""

import re

_ACTIVE = {
    "javascript": re.compile(rb"/(?:JavaScript|JS)\b"),
    "launch_action": re.compile(rb"/Launch\b"),
    "embedded_file": re.compile(rb"/EmbeddedFile\b"),
    "open_action": re.compile(rb"/OpenAction\b"),
}


def active_content(data: bytes) -> list[str]:
    """Names of active-content markers found in the raw bytes (object streams may hide others)."""
    if not data.startswith(b"%PDF"):
        return []
    return [name for name, rx in _ACTIVE.items() if rx.search(data)]
