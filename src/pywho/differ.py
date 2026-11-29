"""Compare two environment snapshots made with ``pywho --json``."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from pywho._metadata import normalize_name

if TYPE_CHECKING:
    import os

# Compared in this order. Paths are left out on purpose: folder names differ on every
# machine and would drown the differences that matter.
_FIELDS: tuple[tuple[str, ...], ...] = (
    ("interpreter", "version"),
    ("interpreter", "implementation"),
    ("interpreter", "compiler"),
    ("interpreter", "architecture"),
    ("interpreter", "build_date"),
    ("platform", "system"),
    ("platform", "release"),
    ("platform", "machine"),
    ("venv", "is_active"),
    ("venv", "type"),
    ("package_manager",),
    ("pip_version",),
)


@dataclass(frozen=True)
class FieldChange:
    """One environment field with a different value in each snapshot."""

    name: str  # dotted path in the snapshot, e.g. "interpreter.version"
    a: object
    b: object


@dataclass(frozen=True)
class PackageChange:
    """One package that differs. A version of None means "not installed there"."""

    name: str
    a: str | None
    b: str | None


@dataclass(frozen=True)
class EnvDiff:
    """Everything that differs between snapshot A and snapshot B."""

    fields: list[FieldChange]
    packages: list[PackageChange]
    packages_compared: bool  # False when a snapshot was made without --packages

    @property
    def has_differences(self) -> bool:
        return bool(self.fields or self.packages)

    def to_dict(self) -> dict[str, object]:
        """Serialize to a JSON-compatible dictionary."""
        return {
            "fields": [{"name": f.name, "a": f.a, "b": f.b} for f in self.fields],
            "packages": [{"name": p.name, "a": p.a, "b": p.b} for p in self.packages],
            "packages_compared": self.packages_compared,
        }


def _require_snapshot(report: object) -> None:
    if not isinstance(report, dict) or "interpreter" not in report:
        raise ValueError("not a snapshot made with `pywho --json`")


def _lookup(report: dict[str, object], keys: tuple[str, ...]) -> object:
    """Read a nested value; anything missing is None."""
    value: object = report
    for key in keys:
        value = value.get(key) if isinstance(value, dict) else None
    return value


def _packages(report: dict[str, object]) -> dict[str, tuple[str, str]]:
    """Map each package's normalized name to its (name, version)."""
    found: dict[str, tuple[str, str]] = {}
    packages = report.get("packages")
    for item in packages if isinstance(packages, list) else []:
        if isinstance(item, dict) and isinstance(item.get("name"), str):
            found[normalize_name(item["name"])] = (item["name"], str(item.get("version")))
    return found


def _packages_listed(report: dict[str, object], packages: dict[str, tuple[str, str]]) -> bool:
    """Whether the snapshot was made with --packages."""
    listed = report.get("packages_listed")
    # Snapshots made before 0.4.0 do not say. There an empty list means "not collected",
    # because `pywho --json` without --packages writes one.
    return bool(packages) if listed is None else bool(listed)


def load_snapshot(path: str | os.PathLike[str]) -> dict[str, object]:
    """Read a snapshot file written by ``pywho --json``.

    Raises OSError when the file cannot be read and ValueError when it is not a snapshot.
    """
    # json.loads on bytes detects UTF-8 and UTF-16; Windows PowerShell's `>` writes UTF-16.
    report = json.loads(Path(path).read_bytes())
    _require_snapshot(report)
    snapshot: dict[str, object] = report
    return snapshot


def diff_reports(a: dict[str, object], b: dict[str, object]) -> EnvDiff:
    """
    Compare two environment reports (``EnvironmentReport.to_dict()`` or loaded snapshots).

    Args:
        a: The first report.
        b: The second report.

    Returns:
        EnvDiff with the fields and packages that differ.
    """
    _require_snapshot(a)
    _require_snapshot(b)

    fields: list[FieldChange] = []
    for keys in _FIELDS:
        before, after = _lookup(a, keys), _lookup(b, keys)
        if before != after:
            fields.append(FieldChange(".".join(keys), before, after))

    mine, theirs = _packages(a), _packages(b)
    packages_compared = _packages_listed(a, mine) and _packages_listed(b, theirs)
    packages: list[PackageChange] = []
    if packages_compared:
        for key in sorted(mine.keys() | theirs.keys()):
            before_pkg, after_pkg = mine.get(key), theirs.get(key)
            before_version = before_pkg[1] if before_pkg else None
            after_version = after_pkg[1] if after_pkg else None
            if before_version != after_version:
                name = (before_pkg or after_pkg or (key, ""))[0]
                packages.append(PackageChange(name, before_version, after_version))

    return EnvDiff(fields=fields, packages=packages, packages_compared=packages_compared)
