"""Shared path helpers."""

from __future__ import annotations

import os


def norm_path(path: str) -> str:
    """Canonical form for comparing paths: symlinks, case and Windows short names resolved."""
    try:
        return os.path.normcase(os.path.realpath(path))
    except OSError:  # a relative path while the current folder no longer exists
        return os.path.normcase(path)


def same_path(a: str | None, b: str | None) -> bool:
    """True when both paths name the same file or folder."""
    if not a or not b:
        return False
    return norm_path(a) == norm_path(b)


def which(command: str, path: str | None = None) -> str | None:
    """Find a command in the folders of PATH, and nowhere else.

    On Windows ``shutil.which`` also looks in the current folder, and looks there first.
    cmd.exe does the same, but PowerShell and Git Bash do not, and a diagnostic must never
    start a program just because the project folder contains a file of that name.
    """
    if path is None:
        path = os.environ.get("PATH", "")
    names = [command]
    if os.name == "nt":
        # Windows finds "python" as python.exe, python.bat, ... unless an extension is given.
        extensions = [e for e in os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD").split(";") if e]
        if not command.lower().endswith(tuple(e.lower() for e in extensions)):
            names = [command + extension for extension in extensions]
    for folder in path.split(os.pathsep):
        if not os.path.isabs(folder):
            continue  # "", "." and other relative entries all mean the current folder
        for name in names:
            candidate = os.path.join(folder, name)
            if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
                return candidate
    return None
