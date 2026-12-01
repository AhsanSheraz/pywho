"""Shared terminal utilities for ANSI color support."""

from __future__ import annotations

import functools
import os
import re
import sys

# ANSI escape codes
BOLD = "\033[1m"
DIM = "\033[2m"
RESET = "\033[0m"
CYAN = "\033[36m"
GREEN = "\033[32m"
YELLOW = "\033[33m"
BLUE = "\033[34m"
MAGENTA = "\033[35m"
RED = "\033[91m"
WHITE = "\033[37m"

_CONTROL_CHARACTERS = re.compile(r"[\x00-\x1f\x7f-\x9f]")


@functools.lru_cache(maxsize=1)
def supports_color() -> bool:
    """Check if stdout supports ANSI colors.

    Respects non-empty ``NO_COLOR`` (https://no-color.org/) and ``FORCE_COLOR``
    environment variables. Otherwise colors are on only when stdout is a terminal,
    so redirected or piped output stays plain text.
    """
    if os.environ.get("NO_COLOR"):
        return False
    if os.environ.get("FORCE_COLOR"):
        return True
    return hasattr(sys.stdout, "isatty") and sys.stdout.isatty()


def clean(text: object) -> str:
    """Make text from outside safe to print.

    File names, snapshot files and package metadata are not written by pywho. A control
    character in them could move the cursor and erase or rewrite lines of the report,
    so each one is shown as an escape (``\\x1b``) instead of being sent to the terminal.
    """
    return _CONTROL_CHARACTERS.sub(lambda match: f"\\x{ord(match[0]):02x}", str(text))


def colorize(text: object, code: str) -> str:
    """Colorize text if terminal supports it. The text itself is always cleaned."""
    text = clean(text)
    if supports_color():
        return f"{code}{text}{RESET}"
    return text
