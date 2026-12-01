"""Tests for the shared path helpers."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from pywho._paths import norm_path, same_path, which
from tests.helpers import fake_command

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def _name(path: str | None) -> str:
    """The command's file name without its Windows extension."""
    assert path is not None
    return os.path.splitext(os.path.basename(path))[0]


class TestWhich:
    """A command is looked up in the PATH folders and nowhere else."""

    def test_finds_a_command_in_a_path_folder(self, tmp_path: Path) -> None:
        fake_command(tmp_path / "bin", "sometool", prints="hello")

        found = which("sometool", str(tmp_path / "bin"))

        assert found is not None
        assert os.path.samefile(os.path.dirname(found), tmp_path / "bin")
        assert _name(found) == "sometool"

    def test_command_in_the_current_folder_is_not_found(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # cmd.exe runs a file from the current folder before looking at PATH, and
        # shutil.which copies that. PowerShell, Git Bash and POSIX shells do not.
        fake_command(tmp_path / "project", "sometool", prints="from the project")
        (tmp_path / "bin").mkdir()
        monkeypatch.chdir(tmp_path / "project")
        monkeypatch.delenv("NoDefaultCurrentDirectoryInExePath", raising=False)

        assert which("sometool", str(tmp_path / "bin")) is None

    def test_path_folders_are_searched_in_order(self, tmp_path: Path) -> None:
        fake_command(tmp_path / "first", "sometool", prints="first")
        fake_command(tmp_path / "second", "sometool", prints="second")
        search = os.pathsep.join([str(tmp_path / "first"), str(tmp_path / "second")])

        found = which("sometool", search)

        assert found is not None
        assert os.path.samefile(os.path.dirname(found), tmp_path / "first")

    def test_missing_command(self, tmp_path: Path) -> None:
        assert which("no_such_tool_xyz", str(tmp_path)) is None

    def test_relative_path_entry_is_skipped(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # "." or "" in PATH means the current folder, whatever it holds right now.
        fake_command(tmp_path, "sometool", prints="hello")
        monkeypatch.chdir(tmp_path)

        assert which("sometool", os.pathsep.join([".", ""])) is None

    def test_path_comes_from_the_environment_by_default(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        fake_command(tmp_path / "bin", "sometool", prints="hello")
        monkeypatch.setenv("PATH", str(tmp_path / "bin"))

        assert _name(which("sometool")) == "sometool"

    def test_file_that_is_not_a_program_is_not_a_command(self, tmp_path: Path) -> None:
        # No execute permission (POSIX) or no program extension (Windows).
        (tmp_path / "sometool").write_text("just a text file")

        assert which("sometool", str(tmp_path)) is None


class TestSamePath:
    """Two spellings of one place are the same path."""

    def test_different_spellings(self, tmp_path: Path) -> None:
        assert same_path(str(tmp_path), os.path.join(str(tmp_path), "sub", "..")) is True

    def test_different_places(self, tmp_path: Path) -> None:
        assert same_path(str(tmp_path), str(tmp_path / "other")) is False

    def test_missing_value_is_never_the_same(self, tmp_path: Path) -> None:
        assert same_path(None, str(tmp_path)) is False
        assert same_path("", "") is False


class TestNormPath:
    """Paths are compared in one canonical spelling."""

    def test_path_that_cannot_be_resolved_is_still_compared(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def gone(path: str) -> str:
            raise OSError("the current folder no longer exists")

        monkeypatch.setattr(os.path, "realpath", gone)

        assert norm_path("Some/Folder") == os.path.normcase("Some/Folder")
