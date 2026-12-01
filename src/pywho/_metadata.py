"""Shared reader for installed-package metadata."""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from importlib.metadata import Distribution


def read_headers(dist: Distribution) -> dict[str, list[str]]:
    """Return the METADATA headers of *dist*, keyed by lower-case header name.

    Reads the header block directly instead of using ``dist.metadata``. That property
    parses the whole file (long descriptions included) on every access, and what it does
    for a folder without metadata depends on the Python version: empty result, KeyError,
    or MetadataNotFound. A folder without metadata gives an empty dict here.
    """
    try:
        # A wheel has METADATA, an egg-info folder has PKG-INFO, and a single-file
        # egg-info (system packages on Debian and Ubuntu) is itself the metadata.
        text = dist.read_text("METADATA") or dist.read_text("PKG-INFO") or dist.read_text("") or ""
    except (OSError, ValueError):  # unreadable or wrongly encoded file
        return {}
    headers: dict[str, list[str]] = {}
    for line in text.split("\n\n", 1)[0].splitlines():
        key, sep, value = line.partition(":")
        if sep and not line[:1].isspace():  # indented lines continue the previous header
            headers.setdefault(key.strip().lower(), []).append(value.strip())
    return headers


def normalize_name(name: str) -> str:
    """Normalize a package name the way installers compare them (PEP 503)."""
    return re.sub(r"[-_.]+", "-", name).lower()
