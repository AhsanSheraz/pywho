"""Environment health checks — finds the usual causes of "works on my machine"."""

from __future__ import annotations

import json
import os
import re
import site
import sys
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import TYPE_CHECKING

from pywho._metadata import normalize_name, read_headers
from pywho._paths import norm_path, same_path, which

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping


class Status(Enum):
    """Outcome of one check."""

    OK = "ok"
    INFO = "info"  # worth knowing, nothing to fix
    WARN = "warn"  # a likely cause of confusion
    FAIL = "fail"  # the wrong environment is in use


@dataclass(frozen=True)
class CheckResult:
    """What one check found."""

    name: str  # stable id of the check, e.g. "venv" or "packages"
    status: Status
    summary: str
    details: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, object]:
        """Serialize to a JSON-compatible dictionary."""
        return {
            "name": self.name,
            "status": self.status.value,
            "summary": self.summary,
            "details": self.details,
        }


# Sent to the `python` found on PATH. No spaces or quotes, so it survives a .bat/.cmd shim.
# It first drops the current folder from sys.path: a project file named json.py must not
# be imported in place of the real module. The user site counts only when that Python
# uses it (a venv does not).
_DESCRIBE_PYTHON = (
    "import sys;sys.path[0]or(sys.path.pop(0));"
    "import json,site;"
    "print(json.dumps([list(sys.version_info[:2]),sys.prefix,"
    "site.getsitepackages()+[site.getusersitepackages()]*bool(site.ENABLE_USER_SITE)]))"
)
_TIMEOUT = 10  # seconds a command on PATH gets to answer
# "pip 24.0 from /path/to/site-packages/pip (python 3.12)"
_PIP_VERSION = re.compile(r"^pip \S+ from (.+) \(python (\d+\.\d+)\)\s*$", re.MULTILINE)
# Every Python lists pythonXY.zip on sys.path; almost no install has that file.
# Free-threaded builds name it pythonXYt.zip, Windows debug builds pythonXY_d.zip.
_STDLIB_ZIP = re.compile(r"python\d+t?(_d)?\.zip$")


def shell_path() -> str | None:
    """PATH as the user's shell has it.

    uvx (``uv tool run``) starts a tool with the tool's own environment put in front of
    PATH. That entry is not part of the user's shell, so it is left out: otherwise
    `python` on PATH would always seem to be the tool's private interpreter.
    """
    path = os.environ.get("PATH")
    started_by_uv = bool(os.environ.get("UV"))
    activated = same_path(os.environ.get("VIRTUAL_ENV"), sys.prefix)
    if path and started_by_uv and not activated:
        first, _, rest = path.partition(os.pathsep)
        if same_path(first, os.path.dirname(sys.executable)):
            return rest
    return path


def _check_venv(virtual_env: str | None, prefix: str) -> list[CheckResult]:
    """An activated virtual environment must be the Python that is running."""
    if not virtual_env:
        return [CheckResult("venv", Status.OK, "No virtual environment is activated.")]
    if same_path(virtual_env, prefix):
        return [CheckResult("venv", Status.OK, "The activated virtual environment is in use.")]
    return [
        CheckResult(
            "venv",
            Status.FAIL,
            "The activated virtual environment is not the Python that is running.",
            [
                f"activated (VIRTUAL_ENV) -> {virtual_env}",
                f"running                 -> {prefix}",
                f'To check the activated one: pywho --python "{virtual_env}" doctor',
            ],
        )
    ]


def _run(command: list[str]) -> str | None:
    """Run a command and return what it printed, or None when it failed."""
    # Imported where they are used: only `pywho doctor` needs them, and importing
    # them up front would slow the start of every other command.
    import subprocess

    try:
        process = subprocess.Popen(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            # pip prints its own folder. Through a pipe a Windows Python writes in the
            # ANSI code page and fails on a folder name outside it, so ask for UTF-8.
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
            encoding="utf-8",
            errors="replace",
        )
    except OSError:
        return None
    try:
        output, _ = process.communicate(timeout=_TIMEOUT)
    except subprocess.TimeoutExpired:
        # Kill it and do not wait for its output: behind a Windows .bat shim the real
        # program keeps the pipe open, and waiting would last as long as it runs.
        process.kill()
        return None
    return output if process.returncode == 0 else None


def _describe_python(python: str) -> tuple[str, str, list[str]] | None:
    """Ask a Python command for its version, prefix and site-packages folders."""
    lines = (_run([python, "-c", _DESCRIBE_PYTHON]) or "").strip().splitlines()
    try:
        version, prefix, site_dirs = json.loads(lines[-1])
        return ".".join(str(part) for part in version), str(prefix), [str(d) for d in site_dirs]
    except (IndexError, TypeError, ValueError):
        return None


def _check_commands(search_path: str | None, prefix: str) -> list[CheckResult]:
    """`python` and `pip` on PATH must belong to the same environment."""
    python = which("python", search_path) or which("python3", search_path)
    if python is None:
        return [CheckResult("commands", Status.WARN, "No python command was found on PATH.")]
    described = _describe_python(python)
    if described is None:
        summary = "The python command on PATH did not answer."
        return [CheckResult("commands", Status.WARN, summary, [f"python -> {python}"])]
    version, python_prefix, site_dirs = described

    pip = which("pip", search_path) or which("pip3", search_path)
    if pip is None:
        summary = f"python on PATH is Python {version}; there is no pip command on PATH."
        results = [CheckResult("commands", Status.OK, summary, [f"python -> {python}"])]
    else:
        match = _PIP_VERSION.search(_run([pip, "--version"]) or "")
        if match is None:
            summary = "The pip command on PATH did not answer."
            results = [CheckResult("commands", Status.WARN, summary, [f"pip -> {pip}"])]
        else:
            pip_site, pip_python = os.path.dirname(match.group(1)), match.group(2)
            together = pip_python == version and any(same_path(pip_site, d) for d in site_dirs)
            details = [
                f"python -> {python} (Python {version})",
                f"pip    -> {pip} (Python {pip_python})",
                f"pip installs into -> {pip_site}",
            ]
            if together:
                summary = "pip and python on PATH belong to the same environment."
                results = [CheckResult("commands", Status.OK, summary)]
            else:
                summary = "pip and python on PATH belong to different environments."
                results = [CheckResult("commands", Status.FAIL, summary, details)]

    if not same_path(python_prefix, prefix):
        results.append(
            CheckResult(
                "commands",
                Status.INFO,
                "The python command on PATH is not the Python being checked here.",
                [
                    f"python on PATH -> {python}",
                    f"checked here   -> {prefix}",
                    f'To check that one: pywho --python "{python}" doctor',
                ],
            )
        )
    return results


def _check_env_vars(environ: Mapping[str, str]) -> list[CheckResult]:
    """Variables that change where every Python looks for modules."""
    found = [
        f"{name}={environ[name]}" for name in ("PYTHONPATH", "PYTHONHOME") if environ.get(name)
    ]
    if not found:
        return [CheckResult("env-vars", Status.OK, "PYTHONPATH and PYTHONHOME are not set.")]
    summary = "Environment variables change where every Python looks for modules."
    return [CheckResult("env-vars", Status.WARN, summary, found)]


def _check_sys_path(entries: list[str]) -> list[CheckResult]:
    """Folders Python was told to search but that do not exist."""
    missing = [
        e
        for e in entries
        if e
        and not os.path.exists(e)
        and not _STDLIB_ZIP.search(e)
        # the marker setuptools adds for an editable install: read by a path hook, no folder
        and not e.endswith(".__path_hook__")
    ]
    if not missing:
        return [CheckResult("sys-path", Status.OK, "Every sys.path entry exists.")]
    return [
        CheckResult("sys-path", Status.WARN, "sys.path lists entries that do not exist.", missing)
    ]


def _check_packages(entries: list[str]) -> list[CheckResult]:
    """Packages installed in two versions, and package folders left without metadata."""
    import importlib.metadata

    # normalized name -> (version, folder) of every copy, in sys.path order
    copies: dict[str, list[tuple[str, str]]] = {}
    names: dict[str, str] = {}
    broken: list[str] = []
    seen: set[str] = set()

    for entry in entries:
        folder = entry or os.getcwd()
        if norm_path(folder) in seen or not os.path.isdir(folder):
            continue
        seen.add(norm_path(folder))
        try:
            with os.scandir(folder) as items:
                broken.extend(
                    item.path
                    for item in items
                    if item.name.endswith(".dist-info")
                    and item.is_dir()
                    and not os.path.isfile(os.path.join(item.path, "METADATA"))
                )
            dists = list(importlib.metadata.distributions(path=[folder]))
        except OSError:
            continue  # a folder that may not be read must not hide what the others hold
        for dist in dists:
            headers = read_headers(dist)
            if "name" not in headers:
                continue
            key = normalize_name(headers["name"][0])
            names.setdefault(key, headers["name"][0])
            version = headers.get("version", ["unknown"])[0]
            copies.setdefault(key, []).append((version, folder))

    results: list[CheckResult] = []
    # The same version in two folders is harmless (an editable install keeps metadata
    # next to its source too). Two different versions is the confusing case.
    twice = [
        f"{names[key]}: " + ", ".join(f"{version} in {folder}" for version, folder in found)
        for key, found in copies.items()
        if len({version for version, _ in found}) > 1
    ]
    if twice:
        summary = "Some packages are installed in two versions; Python uses the first copy."
        results.append(CheckResult("packages", Status.WARN, summary, twice))
    if broken:
        summary = "Some package folders have no metadata (left by a failed install or uninstall)."
        results.append(CheckResult("packages", Status.WARN, summary, sorted(broken)))
    return results or [CheckResult("packages", Status.OK, "No duplicate or broken packages.")]


def _is_hidden(path: Path) -> bool:
    """True for a .pth file that Python skips: a leading dot or the hidden attribute."""
    import stat

    info = path.lstat()
    return bool(
        path.name.startswith(".")
        or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_HIDDEN
        or getattr(info, "st_flags", 0) & stat.UF_HIDDEN
    )


def _decode_pth(raw: bytes) -> str:
    """Decode a .pth file the way this Python reads it."""
    import locale

    # UTF-8 first, then the locale encoding: that is Python 3.12.4 and newer. Older
    # versions know the locale encoding only, so a UTF-8 file with a non-ASCII path is
    # misread by them and the folder silently never reaches sys.path.
    if sys.version_info >= (3, 12, 4):
        try:
            return raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            pass
    # The locale's real encoding: getencoding() (3.11+) is what Python itself uses here,
    # and UTF-8 mode, the default from 3.15 on, does not change its answer.
    get_encoding = getattr(locale, "getencoding", None)
    encoding = get_encoding() if get_encoding else locale.getpreferredencoding(False)
    return raw.decode(encoding, errors="replace")


def _check_pth_files(site_dirs: list[str]) -> list[CheckResult]:
    """.pth files add folders to sys.path; a stale one silently adds nothing."""
    stale: list[str] = []
    runs_code: list[str] = []

    for folder in site_dirs:
        if not os.path.isdir(folder):
            continue
        for pth in sorted(Path(folder).glob("*.pth")):
            try:
                if _is_hidden(pth):
                    continue  # Python skips these too
                text = _decode_pth(pth.read_bytes())
            except OSError:
                continue
            for line in text.splitlines():
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                if line.startswith(("import ", "import\t")):
                    if str(pth) not in runs_code:
                        runs_code.append(str(pth))
                    continue
                target = os.path.join(folder, line)
                if not os.path.exists(target):
                    stale.append(f"{pth} -> {target}")

    results: list[CheckResult] = []
    if stale:
        summary = ".pth files point to folders that do not exist (a moved editable install?)."
        results.append(CheckResult("pth-files", Status.WARN, summary, stale))
    else:
        results.append(
            CheckResult("pth-files", Status.OK, "No .pth file points to a missing folder.")
        )
    if runs_code:
        summary = ".pth files run code each time Python starts (normal for some tools)."
        results.append(CheckResult("pth-files", Status.INFO, summary, runs_code))
    return results


def _check_externally_managed(stdlib_dir: str, *, in_venv: bool) -> list[CheckResult]:
    """PEP 668: a Python whose owner (the OS, Homebrew, uv) forbids `pip install` into it."""
    if in_venv or not os.path.isfile(os.path.join(stdlib_dir, "EXTERNALLY-MANAGED")):
        return []
    return [
        CheckResult(
            "externally-managed",
            Status.INFO,
            "This Python is externally managed (PEP 668): pip refuses to install into it.",
            ["Create a virtual environment and install packages there."],
        )
    ]


def run_doctor() -> list[CheckResult]:
    """Run every health check against the current interpreter and shell."""
    import sysconfig

    site_dirs = site.getsitepackages()
    if site.ENABLE_USER_SITE:
        site_dirs.append(site.getusersitepackages())
    in_venv = sys.prefix != sys.base_prefix
    stdlib_dir = sysconfig.get_path("stdlib")

    checks: list[tuple[str, Callable[[], list[CheckResult]]]] = [
        ("venv", lambda: _check_venv(os.environ.get("VIRTUAL_ENV"), sys.prefix)),
        ("commands", lambda: _check_commands(shell_path(), sys.prefix)),
        ("env-vars", lambda: _check_env_vars(os.environ)),
        ("sys-path", lambda: _check_sys_path(sys.path)),
        ("packages", lambda: _check_packages(sys.path)),
        ("pth-files", lambda: _check_pth_files(site_dirs)),
        ("externally-managed", lambda: _check_externally_managed(stdlib_dir, in_venv=in_venv)),
    ]

    results: list[CheckResult] = []
    for name, check in checks:
        try:
            results.extend(check())
        except OSError as exc:
            # One unreadable folder must not hide what the other checks found.
            results.append(CheckResult(name, Status.WARN, f"This check could not run: {exc}"))
    return results
