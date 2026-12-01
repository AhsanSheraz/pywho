"""Tests for the environment health checks."""

from __future__ import annotations

import locale
import os
import site
import sys
import sysconfig
import time
from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest

import pywho
from pywho.doctor import (
    CheckResult,
    Status,
    _check_commands,
    _check_env_vars,
    _check_externally_managed,
    _check_packages,
    _check_pth_files,
    _check_sys_path,
    _check_venv,
    run_doctor,
    shell_path,
)
from tests.helpers import fake_command, fake_dist

if TYPE_CHECKING:
    from pathlib import Path

_THIS_PYTHON = f"{sys.version_info.major}.{sys.version_info.minor}"


def _pip_says(location: object, python: str = _THIS_PYTHON) -> str:
    """The line `pip --version` prints for a pip installed at *location*."""
    return f"pip 24.0 from {location} (python {python})"


def _statuses(results: list[CheckResult]) -> list[Status]:
    return [r.status for r in results]


def _pretend_locale_encoding(monkeypatch: pytest.MonkeyPatch, encoding: str) -> None:
    """Make Python report *encoding* as the encoding of the user's locale."""
    monkeypatch.setattr(locale, "getpreferredencoding", lambda do_setlocale=True: "utf-8")
    # Python 3.11+ has getencoding(): the locale's real encoding, which UTF-8 mode (the
    # default from 3.15 on) does not change. Older versions only have the call above.
    if hasattr(locale, "getencoding"):
        monkeypatch.setattr(locale, "getencoding", lambda: encoding)
    else:
        monkeypatch.setattr(locale, "getpreferredencoding", lambda do_setlocale=True: encoding)


class TestVenvCheck:
    """An activated virtual environment must be the Python that is running."""

    def test_no_activated_environment(self) -> None:
        assert _statuses(_check_venv(None, "/usr")) == [Status.OK]

    def test_activated_environment_is_the_running_python(self, tmp_path: Path) -> None:
        assert _statuses(_check_venv(str(tmp_path), str(tmp_path))) == [Status.OK]

    def test_same_folder_spelled_differently_is_not_a_mismatch(self, tmp_path: Path) -> None:
        spelled = os.path.join(str(tmp_path), "sub", "..")
        assert _statuses(_check_venv(spelled, str(tmp_path))) == [Status.OK]

    def test_activated_environment_differs_from_the_running_python(self, tmp_path: Path) -> None:
        activated = tmp_path / "activated"
        running = tmp_path / "running"

        [result] = _check_venv(str(activated), str(running))

        assert result.status == Status.FAIL
        assert any(str(activated) in line for line in result.details)
        assert any(str(running) in line for line in result.details)


class TestCommandsCheck:
    """`python` and `pip` on PATH must belong to the same environment."""

    def test_pip_and_python_from_the_same_environment(self, tmp_path: Path) -> None:
        fake_command(tmp_path, "python", runs=sys.executable)
        pip_location = os.path.join(sysconfig.get_path("purelib"), "pip")
        fake_command(tmp_path, "pip", prints=_pip_says(pip_location))

        assert _statuses(_check_commands(str(tmp_path), sys.prefix)) == [Status.OK]

    def test_pip_from_another_environment_is_a_problem(self, tmp_path: Path) -> None:
        bin_dir = tmp_path / "bin"
        other_site = tmp_path / "other" / "site-packages"
        fake_command(bin_dir, "python", runs=sys.executable)
        fake_command(bin_dir, "pip", prints=_pip_says(other_site / "pip"))

        [result] = _check_commands(str(bin_dir), sys.prefix)

        assert result.status == Status.FAIL
        assert any(str(other_site) in line for line in result.details)

    def test_pip_for_another_python_version_is_a_problem(self, tmp_path: Path) -> None:
        fake_command(tmp_path, "python", runs=sys.executable)
        pip_location = os.path.join(sysconfig.get_path("purelib"), "pip")
        fake_command(tmp_path, "pip", prints=_pip_says(pip_location, python="2.7"))

        [result] = _check_commands(str(tmp_path), sys.prefix)

        assert result.status == Status.FAIL
        assert any("2.7" in line for line in result.details)

    def test_no_pip_command_is_fine(self, tmp_path: Path) -> None:
        # Environments made by uv have no pip at all.
        fake_command(tmp_path, "python", runs=sys.executable)

        assert _statuses(_check_commands(str(tmp_path), sys.prefix)) == [Status.OK]

    def test_python3_is_used_when_there_is_no_python(self, tmp_path: Path) -> None:
        fake_command(tmp_path, "python3", runs=sys.executable)

        assert _statuses(_check_commands(str(tmp_path), sys.prefix)) == [Status.OK]

    def test_no_python_command_is_a_warning(self, tmp_path: Path) -> None:
        assert _statuses(_check_commands(str(tmp_path), sys.prefix)) == [Status.WARN]

    def test_python_command_that_does_not_answer_is_a_warning(self, tmp_path: Path) -> None:
        fake_command(tmp_path, "python", prints="this is not python")

        assert _statuses(_check_commands(str(tmp_path), sys.prefix)) == [Status.WARN]

    def test_pip_command_that_does_not_answer_is_a_warning(self, tmp_path: Path) -> None:
        fake_command(tmp_path, "python", runs=sys.executable)
        fake_command(tmp_path, "pip", prints="this is not pip")

        assert _statuses(_check_commands(str(tmp_path), sys.prefix)) == [Status.WARN]

    def test_project_file_named_json_does_not_break_the_python_check(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The question sent to `python` must not import files from the current folder.
        fake_command(tmp_path / "bin", "python", runs=sys.executable)
        project = tmp_path / "project"
        project.mkdir()
        (project / "json.py").write_text("raise RuntimeError('the shadow was imported')")
        monkeypatch.chdir(project)

        assert _statuses(_check_commands(str(tmp_path / "bin"), sys.prefix)) == [Status.OK]

    def test_user_site_pip_counts_only_when_python_uses_the_user_site(self, tmp_path: Path) -> None:
        # A venv ignores ~/.local: a pip living there installs for another Python.
        fake_command(tmp_path, "python", runs=sys.executable)
        fake_command(
            tmp_path, "pip", prints=_pip_says(os.path.join(site.getusersitepackages(), "pip"))
        )

        [result] = _check_commands(str(tmp_path), sys.prefix)

        assert result.status == (Status.OK if site.ENABLE_USER_SITE else Status.FAIL)

    def test_command_that_never_returns_is_given_up_on(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # On Windows a .bat shim hides the real python behind cmd.exe; killing the shim
        # must be enough to stop waiting.
        fake_command(
            tmp_path, "python", runs=sys.executable, extra='-c "import time;time.sleep(20)"'
        )
        monkeypatch.setattr("pywho.doctor._TIMEOUT", 1)
        started = time.monotonic()

        results = _check_commands(str(tmp_path), sys.prefix)

        assert _statuses(results) == [Status.WARN]
        assert time.monotonic() - started < 10

    def test_command_in_the_current_folder_is_not_run(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # A project that ships its own python.bat must not get it started by a diagnostic.
        fake_command(tmp_path / "bin", "python", runs=sys.executable)
        fake_command(tmp_path / "project", "python", prints="this is not python")
        monkeypatch.chdir(tmp_path / "project")
        monkeypatch.delenv("NoDefaultCurrentDirectoryInExePath", raising=False)

        assert _statuses(_check_commands(str(tmp_path / "bin"), sys.prefix)) == [Status.OK]

    def test_pip_answer_with_letters_outside_the_code_page_is_read(self, tmp_path: Path) -> None:
        # pip prints its own folder. Through a pipe on Windows that failed inside pip when
        # the folder had letters the ANSI code page lacks; doctor then blamed pip.
        fake_command(tmp_path / "bin", "python", runs=sys.executable)
        answer = tmp_path / "pip_answer.py"
        answer.write_text(
            f"print('pip 24.0 from /Łódź-проект/site-packages/pip (python {_THIS_PYTHON})')",
            encoding="utf-8",
        )
        fake_command(tmp_path / "bin", "pip", runs=sys.executable, extra=f'"{answer}"')

        [result] = _check_commands(str(tmp_path / "bin"), sys.prefix)

        assert result.status == Status.FAIL
        assert any("Łódź-проект" in line for line in result.details)

    def test_python_on_path_from_another_environment_is_noted(self, tmp_path: Path) -> None:
        # pywho installed as a global tool runs under a different Python than `python`.
        fake_command(tmp_path, "python", runs=sys.executable)

        results = _check_commands(str(tmp_path), str(tmp_path / "pywho-tool-env"))

        assert _statuses(results) == [Status.OK, Status.INFO]
        assert "--python" in " ".join(results[1].details)


class TestShellPath:
    """uvx puts the tool's own environment in front of PATH; that is not the user's shell."""

    @staticmethod
    def _path(monkeypatch: pytest.MonkeyPatch, entries: list[str], **env: str) -> str | None:
        for name in ("UV", "VIRTUAL_ENV"):
            monkeypatch.delenv(name, raising=False)
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        monkeypatch.setenv("PATH", os.pathsep.join(entries))
        return shell_path()

    def test_tool_runner_entry_is_dropped(self, monkeypatch: pytest.MonkeyPatch) -> None:
        own = os.path.dirname(sys.executable)
        rest = [os.path.join(os.sep, "usr", "bin"), os.path.join(os.sep, "bin")]

        path = self._path(monkeypatch, [own, *rest], UV="/home/dev/.local/bin/uv")

        assert path == os.pathsep.join(rest)

    def test_path_is_untouched_without_a_tool_runner(self, monkeypatch: pytest.MonkeyPatch) -> None:
        entries = [os.path.dirname(sys.executable), os.path.join(os.sep, "usr", "bin")]

        assert self._path(monkeypatch, entries) == os.pathsep.join(entries)

    def test_activated_environment_stays_on_the_path(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # `uv run` activates the project environment: that entry is the user's own choice.
        entries = [os.path.dirname(sys.executable), os.path.join(os.sep, "usr", "bin")]

        path = self._path(
            monkeypatch, entries, UV="/home/dev/.local/bin/uv", VIRTUAL_ENV=sys.prefix
        )

        assert path == os.pathsep.join(entries)

    def test_other_first_entry_is_kept(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # Not /usr/bin: a system Python lives there, and then it is the entry to drop.
        entries = [os.path.join(os.sep, "no", "such", "folder"), os.path.dirname(sys.executable)]

        path = self._path(monkeypatch, entries, UV="/home/dev/.local/bin/uv")

        assert path == os.pathsep.join(entries)


class TestEnvVarsCheck:
    """Variables that change how every Python starts."""

    def test_clean_environment(self) -> None:
        assert _statuses(_check_env_vars({"PATH": "/usr/bin"})) == [Status.OK]

    @pytest.mark.parametrize("variable", ["PYTHONPATH", "PYTHONHOME"])
    def test_override_is_a_warning(self, variable: str) -> None:
        [result] = _check_env_vars({variable: "/some/dir", "PATH": "/usr/bin"})

        assert result.status == Status.WARN
        assert result.details == [f"{variable}=/some/dir"]

    def test_empty_variable_is_ignored(self) -> None:
        assert _statuses(_check_env_vars({"PYTHONPATH": ""})) == [Status.OK]


class TestSysPathCheck:
    """Folders Python was told to search but that do not exist."""

    def test_existing_entries(self, tmp_path: Path) -> None:
        assert _statuses(_check_sys_path([str(tmp_path), ""])) == [Status.OK]

    def test_missing_entry_is_a_warning(self, tmp_path: Path) -> None:
        gone = str(tmp_path / "gone")

        [result] = _check_sys_path([str(tmp_path), gone])

        assert result.status == Status.WARN
        assert result.details == [gone]

    # free-threaded builds add "t", Windows debug builds "_d"
    @pytest.mark.parametrize("name", ["python312.zip", "python314t.zip", "python313_d.zip"])
    def test_missing_stdlib_zip_is_normal(self, tmp_path: Path, name: str) -> None:
        # Every Python lists pythonXY.zip; almost no install has that file.
        assert _statuses(_check_sys_path([str(tmp_path / name)])) == [Status.OK]

    def test_editable_install_marker_is_not_a_missing_folder(self) -> None:
        # setuptools puts this name on sys.path for an editable install. A path hook reads
        # it; it never was a folder.
        marker = "__editable__.acme_tools-1.0.finder.__path_hook__"

        assert _statuses(_check_sys_path([marker])) == [Status.OK]


class TestPackagesCheck:
    """Installed package metadata that will confuse imports or installers."""

    def test_clean_install(self, tmp_path: Path) -> None:
        fake_dist(tmp_path, "alpha", "1.0")
        fake_dist(tmp_path, "beta", "2.0")

        assert _statuses(_check_packages([str(tmp_path)])) == [Status.OK]

    def test_same_package_installed_twice(self, tmp_path: Path) -> None:
        first = tmp_path / "first"
        second = tmp_path / "second"
        fake_dist(first, "Some.Package", "1.0")
        fake_dist(second, "some-package", "2.0")

        [result] = _check_packages([str(first), str(second)])

        assert result.status == Status.WARN
        [line] = result.details
        assert "Some.Package" in line
        assert f"1.0 in {first}" in line
        assert f"2.0 in {second}" in line

    def test_same_version_in_two_folders_is_not_reported(self, tmp_path: Path) -> None:
        # Normal for an editable install: metadata sits next to the source and in site-packages.
        fake_dist(tmp_path / "site-packages", "alpha", "1.0")
        fake_dist(tmp_path / "src", "alpha", "1.0")

        results = _check_packages([str(tmp_path / "site-packages"), str(tmp_path / "src")])

        assert _statuses(results) == [Status.OK]

    def test_same_folder_listed_twice_is_not_a_duplicate(self, tmp_path: Path) -> None:
        fake_dist(tmp_path, "alpha", "1.0")

        assert _statuses(_check_packages([str(tmp_path), str(tmp_path)])) == [Status.OK]

    def test_folder_without_metadata_is_reported(self, tmp_path: Path) -> None:
        # What a failed uninstall leaves behind.
        fake_dist(tmp_path, "alpha", "1.0")
        broken = tmp_path / "broken-1.0.dist-info"
        broken.mkdir()

        [result] = _check_packages([str(tmp_path)])

        assert result.status == Status.WARN
        assert result.details == [str(broken)]

    @pytest.mark.skipif(
        os.name == "nt" or getattr(os, "geteuid", lambda: 0)() == 0,
        reason="needs POSIX permissions and a user who is not root",
    )
    def test_folder_that_cannot_be_read_does_not_hide_the_others(self, tmp_path: Path) -> None:
        locked = tmp_path / "locked"
        locked.mkdir()
        locked.chmod(0)
        fake_dist(tmp_path / "good", "alpha", "1.0")
        broken = tmp_path / "good" / "broken-1.0.dist-info"
        broken.mkdir()
        try:
            [result] = _check_packages([str(locked), str(tmp_path / "good")])
        finally:
            locked.chmod(0o755)

        assert result.details == [str(broken)]

    def test_missing_folder_on_the_path_is_skipped(self, tmp_path: Path) -> None:
        assert _statuses(_check_packages([str(tmp_path / "gone"), ""])) == [Status.OK]


class TestPthFilesCheck:
    """.pth files add folders to sys.path; a stale one silently adds nothing."""

    def test_no_pth_files(self, tmp_path: Path) -> None:
        assert _statuses(_check_pth_files([str(tmp_path)])) == [Status.OK]

    def test_pth_pointing_to_existing_folders(self, tmp_path: Path) -> None:
        (tmp_path / "relative_dir").mkdir()
        absolute = tmp_path / "absolute_dir"
        absolute.mkdir()
        (tmp_path / "good.pth").write_text(f"# a comment\n\nrelative_dir\n{absolute}\n")

        assert _statuses(_check_pth_files([str(tmp_path)])) == [Status.OK]

    def test_pth_pointing_to_a_missing_folder(self, tmp_path: Path) -> None:
        # Typical after the source folder of an editable install was moved or deleted.
        (tmp_path / "stale.pth").write_text("gone_folder\n")

        [result] = _check_pth_files([str(tmp_path)])

        assert result.status == Status.WARN
        [line] = result.details
        assert str(tmp_path / "stale.pth") in line
        assert str(tmp_path / "gone_folder") in line

    def test_pth_written_in_the_locale_encoding(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Python falls back to the locale encoding for .pth files, and setuptools writes
        # editable installs that way: a path with "é" must not look like a missing folder.
        source = tmp_path / "José" / "src"
        source.mkdir(parents=True)
        (tmp_path / "editable.pth").write_bytes(str(source).encode("cp1252") + b"\n")
        _pretend_locale_encoding(monkeypatch, "cp1252")

        assert _statuses(_check_pth_files([str(tmp_path)])) == [Status.OK]

    def test_utf8_pth_is_judged_the_way_this_python_reads_it(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Python reads .pth files as UTF-8 only from 3.12.4 on. Older versions use the
        # locale encoding, misread the path and silently add nothing to sys.path.
        source = tmp_path / "José" / "src"
        source.mkdir(parents=True)
        (tmp_path / "editable.pth").write_bytes(str(source).encode("utf-8") + b"\n")
        _pretend_locale_encoding(monkeypatch, "cp1252")

        expected = Status.OK if sys.version_info >= (3, 12, 4) else Status.WARN
        assert _statuses(_check_pth_files([str(tmp_path)])) == [expected]

    def test_hidden_pth_file_is_ignored_like_python_ignores_it(self, tmp_path: Path) -> None:
        # Python skips .pth files whose name starts with a dot (macOS writes "._x.pth").
        (tmp_path / "._editable.pth").write_text("gone_folder\n")

        assert _statuses(_check_pth_files([str(tmp_path)])) == [Status.OK]

    def test_pth_that_runs_code_is_only_information(self, tmp_path: Path) -> None:
        (tmp_path / "hook.pth").write_text("import sys; sys.dont_write_bytecode = True\n")

        results = _check_pth_files([str(tmp_path)])

        assert _statuses(results) == [Status.OK, Status.INFO]
        assert results[1].details == [str(tmp_path / "hook.pth")]

    def test_missing_site_folder_is_skipped(self, tmp_path: Path) -> None:
        assert _statuses(_check_pth_files([str(tmp_path / "gone")])) == [Status.OK]


class TestExternallyManagedCheck:
    """PEP 668: a system Python that refuses `pip install`."""

    def test_marked_system_python(self, tmp_path: Path) -> None:
        (tmp_path / "EXTERNALLY-MANAGED").write_text("[externally-managed]\n")

        assert _statuses(_check_externally_managed(str(tmp_path), in_venv=False)) == [Status.INFO]

    def test_marker_does_not_matter_inside_a_venv(self, tmp_path: Path) -> None:
        (tmp_path / "EXTERNALLY-MANAGED").write_text("[externally-managed]\n")

        assert _check_externally_managed(str(tmp_path), in_venv=True) == []

    def test_unmarked_python(self, tmp_path: Path) -> None:
        assert _check_externally_managed(str(tmp_path), in_venv=False) == []


class TestRunDoctor:
    """Test the full run against the real environment."""

    def test_every_check_reports(self) -> None:
        results = run_doctor()

        names = {r.name for r in results}
        assert {"venv", "commands", "env-vars", "sys-path", "packages", "pth-files"} <= names
        assert all(r.summary for r in results)

    def test_check_that_cannot_run_is_reported_not_raised(self) -> None:
        with patch("pywho.doctor._check_sys_path", side_effect=OSError("disk went away")):
            results = run_doctor()

        [failed] = [r for r in results if r.name == "sys-path"]
        assert failed.status == Status.WARN
        assert "disk went away" in failed.summary
        assert {"venv", "packages"} <= {r.name for r in results}

    @pytest.fixture
    def quiet_commands(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Skip the check that starts the real `python` and `pip`."""
        monkeypatch.setattr("pywho.doctor._check_commands", lambda *args: [])

    def test_venv_check_compares_the_activated_environment_with_the_running_python(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, quiet_commands: None
    ) -> None:
        monkeypatch.setattr(sys, "prefix", str(tmp_path))

        monkeypatch.setenv("VIRTUAL_ENV", str(tmp_path))
        assert [r.status for r in run_doctor() if r.name == "venv"] == [Status.OK]

        monkeypatch.setenv("VIRTUAL_ENV", str(tmp_path / "other"))
        assert [r.status for r in run_doctor() if r.name == "venv"] == [Status.FAIL]

    def test_commands_check_looks_on_the_path_of_the_users_shell(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr("pywho.doctor.shell_path", lambda: str(tmp_path))  # an empty folder

        [result] = [r for r in run_doctor() if r.name == "commands"]

        assert result.summary == "No python command was found on PATH."

    def test_sys_path_check_gets_the_real_sys_path(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, quiet_commands: None
    ) -> None:
        monkeypatch.syspath_prepend(str(tmp_path / "missing"))

        [result] = [r for r in run_doctor() if r.name == "sys-path"]

        assert result.status == Status.WARN
        assert str(tmp_path / "missing") in result.details

    def test_packages_check_gets_the_real_sys_path(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, quiet_commands: None
    ) -> None:
        broken = tmp_path / "broken-1.0.dist-info"
        broken.mkdir()
        monkeypatch.syspath_prepend(str(tmp_path))

        found = [r for r in run_doctor() if r.name == "packages"]

        assert any(str(broken) in r.details for r in found)

    def test_pth_check_gets_the_site_folders(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, quiet_commands: None
    ) -> None:
        (tmp_path / "stale.pth").write_text("gone_folder\n")
        monkeypatch.setattr(site, "getsitepackages", lambda: [str(tmp_path)])

        found = [r for r in run_doctor() if r.name == "pth-files"]

        assert any(r.status == Status.WARN for r in found)

    def test_externally_managed_marker_counts_only_outside_a_virtual_environment(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, quiet_commands: None
    ) -> None:
        (tmp_path / "EXTERNALLY-MANAGED").write_text("[externally-managed]\n")
        monkeypatch.setattr(sysconfig, "get_path", lambda name: str(tmp_path))
        monkeypatch.setattr(sys, "base_prefix", str(tmp_path / "base"))

        monkeypatch.setattr(sys, "prefix", str(tmp_path / "venv"))
        assert "externally-managed" not in {r.name for r in run_doctor()}

        monkeypatch.setattr(sys, "prefix", str(tmp_path / "base"))
        assert "externally-managed" in {r.name for r in run_doctor()}

    def test_available_from_the_top_level_package(self) -> None:
        assert pywho.run_doctor is run_doctor
        assert pywho.CheckResult is CheckResult

    def test_to_dict(self) -> None:
        result = CheckResult("venv", Status.FAIL, "wrong Python", ["a", "b"])

        assert result.to_dict() == {
            "name": "venv",
            "status": "fail",
            "summary": "wrong Python",
            "details": ["a", "b"],
        }


class TestUnusualFiles:
    """Things on disk that are not what their names promise."""

    def test_python_command_that_cannot_start_is_a_warning(self, tmp_path: Path) -> None:
        broken = tmp_path / ("python.exe" if os.name == "nt" else "python")
        broken.write_bytes(b"\x00 this is not a program")
        broken.chmod(0o755)

        assert _statuses(_check_commands(str(tmp_path), sys.prefix)) == [Status.WARN]

    def test_folder_named_like_a_pth_file_is_skipped(self, tmp_path: Path) -> None:
        (tmp_path / "odd.pth").mkdir()

        assert _statuses(_check_pth_files([str(tmp_path)])) == [Status.OK]
