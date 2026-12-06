from __future__ import annotations

import ipaddress
import os
import re
from pathlib import Path
from urllib.parse import urlparse


SECRET_PATTERNS = (
    re.compile(r"(re_[A-Za-z0-9_]{16,})"),
    re.compile(r"(sk-[A-Za-z0-9_\-]{16,})"),
    re.compile(r"(xox[baprs]-[A-Za-z0-9\-]{16,})"),
    re.compile(r"(Bearer\s+[A-Za-z0-9\._\-]{12,})", re.IGNORECASE),
)

BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "metadata.google.internal",
    "metadata",
}


def is_safe_public_url(url: str) -> bool:
    """Validate that a URL is an external HTTPS/HTTP address and not a local/private SSRF target."""
    if not url or not isinstance(url, str):
        return False
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("https", "http"):
        return False
    host = (parsed.hostname or "").strip().lower()
    if not host or host in BLOCKED_HOSTNAMES or host.endswith(".local") or host.endswith(".internal"):
        return False
    try:
        ip = ipaddress.ip_address(host)
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            return False
    except ValueError:
        # Hostname (not raw IP); require at least one dot for a public FQDN
        if "." not in host:
            return False
    return True


def redact_secrets(text: str) -> str:
    """Scrub API tokens and bearer headers before writing logs or morning reports."""
    if not text:
        return text
    cleaned = text
    for pattern in SECRET_PATTERNS:
        cleaned = pattern.sub("[REDACTED]", cleaned)
    return cleaned


def harden_file_permissions(path: str | Path, mode: int = 0o600) -> None:
    """Restrict sensitive state files (SQLite DB, session cookies) to owner-only access."""
    file_path = Path(path)
    if file_path.exists():
        try:
            os.chmod(file_path, mode)
        except OSError:
            pass
