"""Terminal formatting for doctor results."""

from __future__ import annotations

from pywho._terminal import BOLD, CYAN, DIM, GREEN, RED, YELLOW, clean
from pywho._terminal import colorize as _c
from pywho.doctor import CheckResult, Status

_TAGS = {
    Status.OK: (" OK ", GREEN),
    Status.INFO: ("INFO", CYAN),
    Status.WARN: ("WARN", YELLOW),
    Status.FAIL: ("FAIL", RED),
}


def format_doctor(results: list[CheckResult]) -> str:
    """Format doctor results for terminal display."""
    lines: list[str] = []
    lines.append("")
    lines.append(_c("  pywho doctor", BOLD + CYAN))
    lines.append(_c("  " + "=" * 12, DIM))
    lines.append("")

    for result in results:
        tag, color = _TAGS[result.status]
        lines.append(f"  [{_c(tag, BOLD + color)}] {clean(result.summary)}")
        lines.extend(f"         {_c(detail, DIM)}" for detail in result.details)

    problems = sum(r.status is Status.FAIL for r in results)
    warnings = sum(r.status is Status.WARN for r in results)
    lines.append("")
    if problems or warnings:
        counts = [
            f"{problems} problem{'' if problems == 1 else 's'}",
            f"{warnings} warning{'' if warnings == 1 else 's'}",
        ]
        lines.append(_c(f"  {', '.join(counts)}", BOLD + (RED if problems else YELLOW)))
    else:
        lines.append(_c("  No problems found.", BOLD + GREEN))
    lines.append("")
    return "\n".join(lines)
