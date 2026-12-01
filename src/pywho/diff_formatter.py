"""Terminal formatting for snapshot comparisons."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pywho._terminal import BOLD, CYAN, DIM, GREEN, RED, WHITE, YELLOW, clean
from pywho._terminal import colorize as _c

if TYPE_CHECKING:
    from pywho.differ import EnvDiff


def _show(value: object) -> str:
    return "(none)" if value is None else str(value)


def format_diff(diff: EnvDiff, a_label: str, b_label: str) -> str:
    """Format a snapshot comparison for terminal display."""
    lines: list[str] = []
    lines.append("")
    lines.append(_c("  pywho diff", BOLD + CYAN))
    lines.append(_c("  " + "=" * 10, DIM))
    lines.append(f"    {_c('A:', WHITE)} {clean(a_label)}")
    lines.append(f"    {_c('B:', WHITE)} {clean(b_label)}")

    if not diff.has_differences:
        lines.append("")
        lines.append(_c("  No differences.", GREEN))

    if diff.fields:
        lines.append("")
        lines.append(_c("  Environment", BOLD + CYAN))
        for field in diff.fields:
            before, after = _c(_show(field.a), RED), _c(_show(field.b), GREEN)
            lines.append(f"    {_c(field.name + ':', WHITE)} {before} -> {after}")

    if diff.packages:
        only_a = [f"{p.name} {p.a}" for p in diff.packages if p.b is None]
        only_b = [f"{p.name} {p.b}" for p in diff.packages if p.a is None]
        changed = [
            f"{p.name} {p.a} -> {p.b}" for p in diff.packages if p.a is not None and p.b is not None
        ]
        lines.append("")
        lines.append(_c("  Packages", BOLD + CYAN))
        for title, entries in (
            ("Only in A", only_a),
            ("Only in B", only_b),
            ("Different version", changed),
        ):
            if entries:
                lines.append(f"    {_c(f'{title} ({len(entries)})', WHITE)}")
                lines.extend(f"      {clean(entry)}" for entry in entries)

    if not diff.packages_compared:
        lines.append("")
        lines.append(_c("  Packages were not compared: a snapshot has no package list.", YELLOW))
        lines.append(_c("  Make both snapshots with: pywho --json --packages", DIM))

    lines.append("")
    return "\n".join(lines)
