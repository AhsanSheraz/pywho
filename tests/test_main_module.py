"""Tests for python -m pywho."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from pathlib import Path

# Modules pywho imports itself, at start-up or on demand. A project file with one of these
# names must be reported by pywho, never imported by it. (Names that Python needs before
# it can run `-m` at all, such as functools on 3.10, are out of pywho's hands and not listed.)
_USED_BY_PYWHO = (
    "argparse",
    "csv",
    "dataclasses",
    "email",
    "enum",
    "json",
    "pathlib",
    "platform",
    "shutil",
    "subprocess",
    "zipfile",
)


def _run_module(folder: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run `python -m pywho ...` with *folder* as the current folder."""
    return subprocess.run(
        [sys.executable, "-m", "pywho", *args],
        cwd=folder,
        capture_output=True,
        text=True,
        timeout=120,
        env={**os.environ, "NO_COLOR": "1"},
    )


@pytest.fixture
def shadowing_project(tmp_path: Path) -> Path:
    """A folder with a file named after every module pywho uses; importing one fails."""
    for name in _USED_BY_PYWHO:
        (tmp_path / f"{name}.py").write_text(f"raise RuntimeError('local {name}.py was imported')")
    return tmp_path


class TestMainModule:
    """Test running pywho as a module."""

    def test_run_as_module(self) -> None:
        """Test running pywho via 'python -m pywho'."""
        result = subprocess.run(
            [sys.executable, "-m", "pywho", "--json"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert result.returncode == 0
        assert "interpreter" in result.stdout

    def test_scan_reports_project_files_instead_of_importing_them(
        self, shadowing_project: Path
    ) -> None:
        # `python -m pywho` starts with the current folder first on sys.path.
        result = _run_module(shadowing_project, "scan", ".", "--json", "--no-installed")

        assert result.returncode == 1, result.stderr
        found = sorted(entry["module"] for entry in json.loads(result.stdout))
        assert found == sorted(_USED_BY_PYWHO)

    @pytest.mark.parametrize(
        "command",
        [["--json", "--packages"], ["doctor", "--json"], ["trace", "pytest", "--json"]],
    )
    def test_every_command_survives_project_files_named_like_its_imports(
        self, shadowing_project: Path, command: list[str]
    ) -> None:
        result = _run_module(shadowing_project, *command)

        assert "was imported" not in result.stderr, result.stderr
        json.loads(result.stdout)

    def test_trace_still_searches_the_current_folder_first(self, tmp_path: Path) -> None:
        (tmp_path / "colorsys.py").write_text("# shadow")

        result = _run_module(tmp_path, "trace", "colorsys")

        assert result.returncode == 1, result.stderr
        assert "shadows stdlib module 'colorsys'" in result.stdout


class TestEntryPoints:
    """The `__main__` blocks, run in this process so coverage sees them."""

    def test_module_runs_the_cli(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        import runpy

        monkeypatch.setattr(sys, "argv", ["pywho", "--version"])

        with pytest.raises(SystemExit, match="0"):
            runpy.run_module("pywho", run_name="__main__", alter_sys=False)
        assert capsys.readouterr().out.startswith("pywho ")

    def test_bootstrap_does_nothing_when_imported(self) -> None:
        import pywho._bootstrap  # its work is guarded by __name__ == "__main__"

        assert pywho._bootstrap.__name__ == "pywho._bootstrap"
