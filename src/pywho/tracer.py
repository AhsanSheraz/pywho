"""Import resolution tracer — explains where an import resolves and why."""

from __future__ import annotations

import contextlib
import functools
import importlib.machinery
import importlib.util
import os
import re
import sys
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING

from pywho._metadata import normalize_name, read_headers
from pywho._paths import norm_path, same_path

if TYPE_CHECKING:
    from collections.abc import Iterator


class ModuleType(Enum):
    """Classification of a resolved module."""

    STDLIB = "stdlib"
    THIRD_PARTY = "third-party"
    LOCAL = "local"
    BUILTIN = "builtin"
    FROZEN = "frozen"
    NOT_FOUND = "not-found"


class SearchResult(Enum):
    """Result of checking a single sys.path entry."""

    FOUND = "found"
    NOT_FOUND = "not-found"
    SKIPPED = "skipped"


@dataclass(frozen=True)
class PathSearchEntry:
    """One entry in the sys.path search log."""

    path: str
    result: SearchResult
    candidate: str | None = None  # file that was found (if any)
    index: int = 0  # position of this entry in sys.path


@dataclass(frozen=True)
class ShadowWarning:
    """A detected import shadow."""

    shadow_path: str
    shadowed_module: str
    description: str


@dataclass(frozen=True)
class ProvidingPackage:
    """The installed distribution a traced module belongs to."""

    name: str  # install name, e.g. "PyYAML" for the module "yaml"
    version: str
    installer: str | None  # the tool that installed it: "pip", "uv", "conda", ...
    required_by: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class TraceReport:
    """Complete import resolution trace for a single module."""

    module_name: str
    resolved_path: str | None
    module_type: ModuleType
    is_package: bool
    is_cached: bool
    submodule_of: str | None
    search_log: list[PathSearchEntry] = field(default_factory=list)
    shadows: list[ShadowWarning] = field(default_factory=list)
    error: str | None = None  # why the lookup failed, when it was more than "not found"
    provided_by: list[ProvidingPackage] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        """Serialize to a JSON-compatible dictionary."""
        return {
            "module_name": self.module_name,
            "resolved_path": self.resolved_path,
            "module_type": self.module_type.value,
            "is_package": self.is_package,
            "is_cached": self.is_cached,
            "submodule_of": self.submodule_of,
            "error": self.error,
            "provided_by": [
                {
                    "name": p.name,
                    "version": p.version,
                    "installer": p.installer,
                    "required_by": p.required_by,
                }
                for p in self.provided_by
            ],
            "search_log": [
                {
                    "index": e.index,
                    "path": e.path,
                    "result": e.result.value,
                    "candidate": e.candidate,
                }
                for e in self.search_log
            ],
            "shadows": [
                {
                    "shadow_path": s.shadow_path,
                    "shadowed_module": s.shadowed_module,
                    "description": s.description,
                }
                for s in self.shadows
            ],
        }


def _in_site_packages(path: str) -> bool:
    """True for a file that a package manager installed (pip, uv, conda, apt)."""
    return "site-packages" in path or "dist-packages" in path


@functools.lru_cache(maxsize=1)
def _stdlib_dirs() -> tuple[str, ...]:
    """Folders that hold the standard library, extension modules included."""
    import sysconfig  # only tracing needs it; keeps every other command's start fast

    dirs = {
        sysconfig.get_path("stdlib"),
        os.path.dirname(os.__file__),
        sysconfig.get_config_var("DESTSHARED"),  # POSIX: .../lib-dynload
        os.path.join(sys.base_exec_prefix, "DLLs"),  # Windows
    }
    return tuple(norm_path(d) + os.sep for d in dirs if d)


def _in_stdlib(path: str) -> bool:
    """True for a file that ships with Python itself."""
    # site-packages usually sits inside the stdlib folder, so rule it out first.
    return not _in_site_packages(path) and norm_path(path).startswith(_stdlib_dirs())


# Python imports these itself while it starts, before a program's folder is put on
# sys.path, so a file in that folder can never take their place. Python 3.11+ compiles
# most of them into the interpreter and the finders already agree; 3.10 and `encodings`
# need to be told.
_STARTUP_MODULES = frozenset(
    {"abc", "codecs", "encodings", "genericpath", "io", "os", "site", "stat", os.path.__name__}
)


def _find_top_level(name: str) -> importlib.machinery.ModuleSpec | None:
    """Find a top-level module by asking the import finders directly, importing nothing."""
    if name in _STARTUP_MODULES and name in sys.modules:
        return importlib.util.find_spec(name)  # the copy Python is already running with
    for finder in sys.meta_path:
        find = getattr(finder, "find_spec", None)
        spec: importlib.machinery.ModuleSpec | None = find(name, None) if find else None
        if spec is not None:
            return spec
    return None


def _find_spec(name: str) -> importlib.machinery.ModuleSpec | None:
    """Find a module the way a fresh interpreter would.

    ``importlib.util.find_spec`` answers from ``sys.modules`` first. That describes this
    process (pywho has already imported json, os, ...), not the user's program, so the
    finders are asked directly.
    """
    top, _, rest = name.partition(".")
    spec = _find_top_level(top)
    if not rest:
        return spec

    loaded = sys.modules.get(top)
    loaded_spec = getattr(loaded, "__spec__", None)
    same_copy = (
        spec is not None
        and loaded_spec is not None
        and same_path(_resolved_path(spec), _resolved_path(loaded_spec))
    )
    if loaded is None or same_copy:
        # Python imports the parent package to find a submodule; let it do so. This
        # runs the package's own code: the one case where tracing executes anything.
        return importlib.util.find_spec(name)

    # This process holds another copy of the parent than a fresh program would import
    # (a project file hides a module pywho uses itself). Follow the fresh copy on disk.
    parent = top
    for part in rest.split("."):
        if spec is None:
            raise ModuleNotFoundError(f"No module named {parent!r}")
        if spec.submodule_search_locations is None:
            raise ModuleNotFoundError(
                f"No module named '{parent}.{part}'; {parent!r} is not a package"
            )
        parent = f"{parent}.{part}"
        spec = importlib.machinery.PathFinder.find_spec(
            parent, list(spec.submodule_search_locations)
        )
    return spec


def _resolved_path(spec: importlib.machinery.ModuleSpec) -> str | None:
    """The file or folder a module spec points at."""
    if spec.origin == "frozen":
        # Frozen stdlib modules (os, io, ...) are compiled into Python but know their file.
        filename = getattr(spec.loader_state, "filename", None)
        return filename if isinstance(filename, str) else "frozen"
    if spec.origin is None and spec.submodule_search_locations:
        # Namespace package: a folder without __init__.py, so there is no single file.
        return next(iter(spec.submodule_search_locations), None)
    return spec.origin


def _classify_module(
    spec: importlib.machinery.ModuleSpec | None,
    path: str | None,
) -> ModuleType:
    """Classify a module by where it lives, never by its name alone."""
    if spec is None:
        return ModuleType.NOT_FOUND

    if spec.origin == "built-in":
        return ModuleType.BUILTIN

    if path is None or path == "frozen":
        return ModuleType.FROZEN if spec.origin == "frozen" else ModuleType.LOCAL

    if _in_site_packages(path):
        return ModuleType.THIRD_PARTY

    if _in_stdlib(path):
        return ModuleType.STDLIB

    return ModuleType.LOCAL


def _candidate_in(path: str, top_level: str) -> str | None:
    """Return the file in *path* that an import of *top_level* would use, if any."""
    try:
        # The names exactly as stored: an import is case-sensitive even on a disk that is
        # not, so JSON.py is no match for `import json`.
        names = set(os.listdir(path))
    except OSError:
        return None
    # Same order as Python's own finder: a package before a module, and within each a
    # compiled extension, then source (.py, on Windows also .pyw), then bare bytecode.
    suffixes = (
        *importlib.machinery.EXTENSION_SUFFIXES,
        *importlib.machinery.SOURCE_SUFFIXES,
        *importlib.machinery.BYTECODE_SUFFIXES,
    )
    # os.path.isfile answers False for a folder that may not be entered; Path.is_file()
    # raises PermissionError there on Python 3.10 to 3.12.
    if top_level in names:
        for suffix in suffixes:
            init = os.path.join(path, top_level, f"__init__{suffix}")
            if os.path.isfile(init):
                return init
    for suffix in suffixes:
        module = os.path.join(path, f"{top_level}{suffix}")
        if f"{top_level}{suffix}" in names and os.path.isfile(module):
            return module
    return None


def _find_candidates_on_path(
    name: str,
    search_paths: list[str],
) -> list[PathSearchEntry]:
    """Walk sys.path and check each entry for the module."""
    top_level = name.split(".")[0]
    entries: list[PathSearchEntry] = []

    for index, path_str in enumerate(search_paths):
        if not path_str:
            try:
                path_str = os.getcwd()
            except OSError:  # the current folder was deleted
                entries.append(PathSearchEntry("", SearchResult.SKIPPED, index=index))
                continue

        if not os.path.isdir(path_str):
            entries.append(PathSearchEntry(path_str, SearchResult.SKIPPED, index=index))
            continue

        candidate = _candidate_in(path_str, top_level)
        result = SearchResult.FOUND if candidate else SearchResult.NOT_FOUND
        entries.append(PathSearchEntry(path_str, result, candidate, index))

    return entries


def _detect_shadows(
    name: str,
    search_log: list[PathSearchEntry],
    resolved_path: str | None = None,
) -> list[ShadowWarning]:
    """Detect files that hide another copy of the module further down sys.path.

    *resolved_path* is the file Python really uses for the top-level module.
    """
    shadows: list[ShadowWarning] = []

    found_entries = [e for e in search_log if e.result == SearchResult.FOUND]
    if len(found_entries) <= 1:
        return shadows

    # The winner is the file Python really resolved. A frozen module such as `os` wins
    # over any file on sys.path, so an earlier hit is not always the winner.
    winner_at = next(
        (i for i, e in enumerate(found_entries) if same_path(e.candidate, resolved_path)),
        None,
    )
    if winner_at is None:
        if resolved_path is not None:
            # Resolved to something that is not a file on sys.path (a built-in module,
            # a custom finder): none of the files found is in use, so none shadows.
            return shadows
        winner_at = 0  # not resolved at all: the first hit is the best guess
    winner = found_entries[winner_at]
    if winner.candidate is None:
        return shadows

    top_level = name.split(".")[0]

    # A file outside the standard library that wins over a stdlib module
    if top_level in sys.stdlib_module_names and not _in_stdlib(winner.candidate):
        shadows.append(
            ShadowWarning(
                shadow_path=winner.candidate,
                shadowed_module=top_level,
                description=f"'{winner.candidate}' shadows stdlib module '{top_level}'",
            )
        )

    # Installed copies further down the path that the winner hides
    for other in found_entries[winner_at + 1 :]:
        if (
            other.candidate
            and other.candidate != winner.candidate
            and _in_site_packages(other.candidate)
        ):
            shadows.append(
                ShadowWarning(
                    shadow_path=winner.candidate,
                    shadowed_module=top_level,
                    description=(
                        f"'{winner.candidate}' shadows installed package at '{other.candidate}'"
                    ),
                )
            )

    return shadows


_REQUIREMENT_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def _find_providers(top_level: str, resolved_path: str) -> list[ProvidingPackage]:
    """Find the installed distributions that own a module, and what requires them.

    The owner is the distribution whose RECORD lists the resolved file (for a namespace
    package: anything inside the resolved folder). One pass over the installed metadata.
    Environment markers are not evaluated: a requirement counts unless it belongs to an
    optional extra.
    """
    # Slow to import (about a fifth of pywho's start-up), and only this lookup needs it.
    import importlib.metadata

    def as_written(path: str) -> str:
        return os.path.normcase(os.path.abspath(path))

    # The resolved file in two spellings: with links followed, and as the import system
    # wrote it. A package that is linked into site-packages (Homebrew, Nix, stow) sits in
    # its install folder only in the second.
    spellings = [(spell(resolved_path), spell) for spell in (norm_path, as_written)]
    # RECORD keeps the case the files were installed with; both spellings lower-case on Windows.
    flags = re.MULTILINE | (re.IGNORECASE if os.name == "nt" else 0)
    # install folder -> pattern for the resolved file's RECORD line (None: file not in it)
    record_line: dict[str, re.Pattern[str] | None] = {}
    owners: dict[str, tuple[str, str, str | None]] = {}
    required_by: dict[str, set[str]] = {}

    for dist in importlib.metadata.distributions():
        headers = read_headers(dist)
        if "name" not in headers:
            continue  # a folder left behind by a failed uninstall
        name = headers["name"][0]

        for requirement in headers.get("requires-dist", []):
            spec, _, marker = requirement.partition(";")
            match = _REQUIREMENT_NAME.match(spec.strip())
            if match and "extra" not in marker:
                required_by.setdefault(normalize_name(match.group()), set()).add(name)

        location = str(dist.locate_file(""))
        if location not in record_line:
            record_line[location] = None
            for target, spell in spellings:
                base = spell(location) + os.sep
                if target.startswith(base):
                    relative = target[len(base) :].replace(os.sep, "/")
                    record_line[location] = re.compile(rf"^{re.escape(relative)}[,/]", flags)
                    break
        pattern = record_line[location]
        if pattern is None:
            continue

        try:
            record = dist.read_text("RECORD")
            if record is not None:
                owner = pattern.search(record) is not None
            else:  # no file list (some system packages): trust the declared top level
                owner = top_level in (dist.read_text("top_level.txt") or "").split()
            installer = (dist.read_text("INSTALLER") or "").strip() or None if owner else None
        except (OSError, ValueError):  # unreadable or wrongly encoded file
            continue
        if owner:
            owners[normalize_name(name)] = (name, headers.get("version", ["unknown"])[0], installer)

    return [
        ProvidingPackage(name, version, installer, sorted(required_by.get(key, ())))
        for key, (name, version, installer) in sorted(owners.items())
    ]


@contextlib.contextmanager
def _started_in(folder: str | None) -> Iterator[None]:
    """Arrange sys.path as it is for a program started in *folder*; undo it afterwards."""
    # Such a program has the folder as sys.path[0]. Being listed further down (an editable
    # install does that) is not the same thing, so only a first entry counts as "already".
    if folder is None or (sys.path and same_path(sys.path[0] or os.curdir, folder)):
        yield
        return

    # sys.path[0] of the running command is its own script folder or, for a Windows
    # launcher, the .exe itself. The traced program has its own folder there instead.
    first = norm_path(sys.path[0]) if sys.path else ""
    launcher_dir = os.path.dirname(norm_path(sys.argv[0])) if sys.argv and sys.argv[0] else ""
    replaced: str | None = None
    if launcher_dir and (
        first == launcher_dir
        or (os.path.dirname(first) == launcher_dir and not os.path.isdir(first))
    ):
        replaced = sys.path[0]
        sys.path[0] = folder
    else:
        sys.path.insert(0, folder)
    try:
        yield
    finally:
        if folder in sys.path:
            position = sys.path.index(folder)
            if replaced is not None:
                sys.path[position] = replaced
            else:
                del sys.path[position]


def trace_import(
    module_name: str,
    *,
    verbose: bool = False,
    from_folder: str | None = None,
) -> TraceReport:
    """
    Trace the import resolution for a module name.

    A top-level name is looked up without importing anything. A dotted name such as
    ``"os.path"`` imports its parent package first, exactly as Python would.

    Args:
        module_name: The module to trace (e.g., "requests", "json", "os.path").
        verbose: Include all sys.path entries in the search log.
        from_folder: Trace as a program started in this folder would: the folder is
            searched first. ``sys.path`` is put back before the function returns.

    Returns:
        TraceReport with full resolution details.
    """
    # Check if already in sys.modules
    is_cached = module_name in sys.modules

    # While from_folder is on sys.path, a lazy `import x` inside pywho could pick up a
    # file of that name from the folder. So everything needed below is loaded first.
    _stdlib_dirs()

    spec: importlib.machinery.ModuleSpec | None = None
    error: str | None = None
    resolved_path: str | None = None
    is_package = False
    submodule_of: str | None = None
    valid_name = all(part.isidentifier() for part in module_name.split("."))
    with _started_in(from_folder):
        if not valid_name:
            error = "not a valid module name"
        else:
            try:
                spec = _find_spec(module_name)
            except (Exception, SystemExit) as exc:
                # Importing the parent package of a dotted name can run any code at all.
                error = f"{type(exc).__name__}: {exc}"

        if spec is not None:
            resolved_path = _resolved_path(spec)
            is_package = spec.submodule_search_locations is not None
            if "." in module_name:
                submodule_of = module_name.rsplit(".", 1)[0]

        module_type = _classify_module(spec, resolved_path)

        # Build the search log
        search_log = _find_candidates_on_path(module_name, sys.path) if valid_name else []

        # Detect shadows. They are decided by the top-level module: for "pkg.sub" the
        # question is which "pkg" wins.
        winner_path = resolved_path
        if valid_name and "." in module_name:
            try:
                top_spec = _find_top_level(module_name.partition(".")[0])
            except (Exception, SystemExit):
                top_spec = None
            winner_path = _resolved_path(top_spec) if top_spec is not None else None
        shadows = _detect_shadows(module_name, search_log, winner_path)

    # In non-verbose mode, only keep FOUND entries and the first few NOT_FOUND
    if not verbose:
        filtered: list[PathSearchEntry] = []
        not_found_count = 0
        for entry in search_log:
            if entry.result == SearchResult.FOUND:
                filtered.append(entry)
            elif entry.result == SearchResult.NOT_FOUND and not_found_count < 3:
                filtered.append(entry)
                not_found_count += 1
            elif entry.result == SearchResult.SKIPPED:
                continue
        search_log = filtered

    provided_by: list[ProvidingPackage] = []
    if module_type is ModuleType.THIRD_PARTY and resolved_path is not None:
        provided_by = _find_providers(module_name.split(".")[0], resolved_path)

    return TraceReport(
        module_name=module_name,
        resolved_path=resolved_path,
        module_type=module_type,
        is_package=is_package,
        is_cached=is_cached,
        submodule_of=submodule_of,
        search_log=search_log,
        shadows=shadows,
        error=error,
        provided_by=provided_by,
    )
