"""Builders for the fake files the tests need: installed packages and PATH commands."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from pathlib import Path


def fake_dist(
    site: Path,
    name: str,
    version: str,
    *,
    record: tuple[str, ...] | None = None,
    top_level: tuple[str, ...] | None = None,
    installer: str | None = None,
    requires: tuple[str, ...] = (),
) -> Path:
    """Write the metadata folder an installer leaves in site-packages."""
    info = site / f"{name.replace('-', '_')}-{version}.dist-info"
    info.mkdir(parents=True)
    headers = ["Metadata-Version: 2.1", f"Name: {name}", f"Version: {version}"]
    headers += [f"Requires-Dist: {req}" for req in requires]
    # The body after the blank line is the long description; it must never be read as headers.
    body = ["", "Long description.", "Name: not-a-header", ""]
    (info / "METADATA").write_text("\n".join([*headers, *body]))
    if record is not None:
        (info / "RECORD").write_text("\n".join([*record, f"{info.name}/METADATA,,", ""]))
    if top_level is not None:
        (info / "top_level.txt").write_text("\n".join([*top_level, ""]))
    if installer is not None:
        (info / "INSTALLER").write_text(installer + "\n")
    return info


def fake_command(
    folder: Path,
    name: str,
    *,
    runs: str | None = None,
    prints: str | None = None,
    extra: str | None = None,
) -> None:
    """Create a command in *folder* that runs another program, or just prints one line.

    With *extra*, the program gets those arguments instead of the caller's.
    """
    folder.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        arguments = extra or "%*"
        body = f'@"{runs}" {arguments}' if runs else f"@echo {prints}"
        # cmd.exe reads a path it must run in the OEM code page; an echoed line is passed
        # on byte for byte, and pywho reads it as UTF-8.
        (folder / f"{name}.cmd").write_text(body + "\n", encoding="oem" if runs else "utf-8")
    else:
        arguments = extra or '"$@"'
        body = f'exec "{runs}" {arguments}' if runs else f"echo '{prints}'"
        script = folder / name
        script.write_text(f"#!/bin/sh\n{body}\n")
        script.chmod(0o755)
