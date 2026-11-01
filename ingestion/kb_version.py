"""Cross-process knowledge-base version stamps.

Every write to a domain's vector store (upload, manual entry, delete, rebuild) calls
``bump(domain)``. Long-lived processes such as Gunicorn web workers compare the stamp
with the one they loaded and rebuild their in-memory indexes when it changes, so one
process's write becomes visible to every other process that shares ``CHROMA_DIR``.
"""

import os
import tempfile
import uuid

from config import CHROMA_DIR, VECTOR_DOMAINS

STAMP_FILENAME = "kb_version"


def _stamp_path(domain: str):
    return CHROMA_DIR / domain / STAMP_FILENAME


def read(domain: str) -> str:
    """Return the domain's current stamp, or an empty string if it was never bumped."""
    try:
        return _stamp_path(domain).read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        return ""


def bump(domain: str) -> str:
    """Atomically write a new stamp for ``domain`` and return it."""
    path = _stamp_path(domain)
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = uuid.uuid4().hex
    with tempfile.NamedTemporaryFile("w", dir=path.parent, prefix=".kb_version-", delete=False) as handle:
        handle.write(stamp)
        temporary = handle.name
    os.replace(temporary, path)
    return stamp


def snapshot() -> tuple[str, ...]:
    """Stamps for every vector domain; changes whenever any knowledge base changes."""
    return tuple(read(domain) for domain in VECTOR_DOMAINS)
