"""Tests for the CLI."""

from __future__ import annotations

import importlib.metadata
import json
import os
import pathlib
import subprocess
import sys
import sysconfig
import venv
from typing import TYPE_CHECKING
from unittest.mock import patch

import pytest

import pywho
from pywho._paths import same_path
from pywho.cli import _find_python, main
from pywho.doctor import CheckResult, Status
from tests.helpers import fake_command

if TYPE_CHECKING:
    from pathlib import Path


class TestCLI:
    """Test the command-line interface."""

    def test_default_exit_zero(self) -> None:
        assert main([]) == 0

    def test_json_output(self, capsys: pytest.CaptureFixture[str]) -> None:
        main(["--json"])
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        assert "interpreter" in data
        assert "platform" in data
        assert "venv" in data
        assert "paths" in data

    def test_json_report_lists_packages_only_when_asked(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main(["--json", "--no-pip"]) == 0
        assert json.loads(capsys.readouterr().out)["packages"] == []

    def test_json_with_packages(self, capsys: pytest.CaptureFixture[str]) -> None:
        main(["--json", "--packages"])
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        assert isinstance(data["packages"], list)
        assert len(data["packages"]) > 0

    def test_version_flag_prints_the_package_version(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        with pytest.raises(SystemExit, match="0"):
            main(["--version"])
        assert capsys.readouterr().out == f"pywho {pywho.__version__}\n"

    def test_version_matches_installed_metadata(self) -> None:
        # Guards against the source and the released package drifting apart again.
        assert pywho.__version__ == importlib.metadata.version("pywho")

    def test_text_output_contains_executable(self, capsys: pytest.CaptureFixture[str]) -> None:
        main([])
        captured = capsys.readouterr()
        assert "Executable" in captured.out
        assert "python" in captured.out.lower()

    def test_packages_flag(self, capsys: pytest.CaptureFixture[str]) -> None:
        main(["--packages"])
        captured = capsys.readouterr()
        assert "Installed Packages" in captured.out

    @pytest.mark.parametrize("skip_pip", [False, True])
    def test_no_pip_flag(self, capsys: pytest.CaptureFixture[str], skip_pip: bool) -> None:
        args = ["--json"]
        if skip_pip:
            args.append("--no-pip")
        with patch("pywho.inspector._get_pip_version", return_value="test-pip") as detect:
            result = main(args)
        assert detect.call_count == (0 if skip_pip else 1)
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        assert "interpreter" in data
        assert data["pip_version"] == (None if skip_pip else "test-pip")
        assert result == 0


class TestCLITrace:
    """Test the trace subcommand via CLI."""

    def test_trace_json_output(self, capsys: pytest.CaptureFixture[str]) -> None:
        result = main(["trace", "os", "--json"])
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        assert data["module_name"] == "os"
        assert result == 0

    def test_json_flag_before_the_subcommand(self, capsys: pytest.CaptureFixture[str]) -> None:
        result = main(["--json", "trace", "os"])
        data = json.loads(capsys.readouterr().out)
        assert data["module_name"] == "os"
        assert result == 0

    def test_trace_text_output(self, capsys: pytest.CaptureFixture[str]) -> None:
        result = main(["trace", "json"])
        captured = capsys.readouterr()
        assert "Import Resolution" in captured.out
        assert result == 0

    def test_trace_with_shadow_returns_nonzero(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        (tmp_path / "colorsys.py").write_text("# shadow")
        monkeypatch.syspath_prepend(str(tmp_path))
        monkeypatch.delitem(sys.modules, "colorsys", raising=False)

        assert main(["trace", "colorsys"]) == 1
        assert "shadows stdlib module 'colorsys'" in capsys.readouterr().out

    def test_trace_looks_in_the_current_folder_first(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        (tmp_path / "colorsys.py").write_text("# shadow")
        monkeypatch.chdir(tmp_path)
        monkeypatch.delitem(sys.modules, "colorsys", raising=False)
        path_before = sys.path.copy()

        assert main(["trace", "colorsys"]) == 1
        assert "shadows stdlib module 'colorsys'" in capsys.readouterr().out
        assert sys.path == path_before

    def test_installed_command_sees_a_shadow_in_the_project_folder(self, tmp_path: Path) -> None:
        # The installed `pywho` command starts with its own folder first on sys.path,
        # not the folder the user is standing in. A launcher outside the project does the same.
        launcher = tmp_path / "bin" / "pywho_launcher.py"
        launcher.parent.mkdir()
        launcher.write_text("import sys\nfrom pywho.cli import main\nsys.exit(main())\n")
        project = tmp_path / "project"
        project.mkdir()
        (project / "colorsys.py").write_text("# shadow")

        result = subprocess.run(
            [sys.executable, str(launcher), "trace", "colorsys"],
            cwd=project,
            capture_output=True,
            text=True,
            timeout=60,
            env={**os.environ, "NO_COLOR": "1"},
        )

        assert result.returncode == 1, result.stdout + result.stderr
        assert "shadows stdlib module 'colorsys'" in result.stdout

    def test_trace_of_a_broken_package_reports_instead_of_crashing(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        pkg = tmp_path / "boom_cli_xyz"
        pkg.mkdir()
        (pkg / "__init__.py").write_text("raise RuntimeError('side effect ran')")
        monkeypatch.syspath_prepend(str(tmp_path))

        assert main(["trace", "boom_cli_xyz.sub"]) == 0
        out = capsys.readouterr().out
        assert "NOT FOUND" in out
        assert "RuntimeError: side effect ran" in out

    def test_path_the_output_encoding_cannot_show_is_escaped_not_fatal(
        self, tmp_path: Path
    ) -> None:
        # Redirected output on Windows uses the ANSI code page; a folder name outside it
        # used to end the run with UnicodeEncodeError.
        project = tmp_path / "zażółć-проект"
        project.mkdir()

        result = subprocess.run(
            [sys.executable, "-m", "pywho", "trace", "os"],
            cwd=project,
            capture_output=True,
            timeout=60,
            env={**os.environ, "PYTHONIOENCODING": "ascii", "NO_COLOR": "1"},
        )

        assert result.returncode == 0, result.stderr.decode("ascii", "replace")
        assert b"za\\u017c\\xf3\\u0142\\u0107" in result.stdout

    def test_json_trace_stays_valid_when_the_parent_package_prints(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        # A dotted name imports its parent package; whatever that prints must not end up
        # in front of the JSON document.
        pkg = tmp_path / "noisy_pkg_xyz"
        pkg.mkdir()
        (pkg / "__init__.py").write_text("print('banner from the package')")
        (pkg / "sub.py").write_text("")
        monkeypatch.chdir(tmp_path)

        assert main(["trace", "noisy_pkg_xyz.sub", "--json"]) == 0

        captured = capsys.readouterr()
        assert json.loads(captured.out)["module_name"] == "noisy_pkg_xyz.sub"
        assert "banner from the package" in captured.err

    def test_trace_leaves_no_bytecode_in_the_project(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        pkg = tmp_path / "quiet_pkg_xyz"
        pkg.mkdir()
        (pkg / "__init__.py").write_text("")
        (pkg / "sub.py").write_text("")
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(sys, "dont_write_bytecode", False)

        assert main(["trace", "quiet_pkg_xyz.sub"]) == 0

        assert not (pkg / "__pycache__").exists()

    def test_trace_works_when_the_current_folder_is_gone(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        def deleted_folder() -> str:
            raise FileNotFoundError("the current folder was deleted")

        monkeypatch.setattr(os, "getcwd", deleted_folder)

        assert main(["trace", "sys"]) == 0
        assert "builtin" in capsys.readouterr().out

    def test_trace_dispatch(self) -> None:
        assert main(["trace", "os"]) == 0


class TestCLIScan:
    """Test the scan subcommand via CLI."""

    def test_scan_clean_directory(self, tmp_path: Path) -> None:
        (tmp_path / "myapp.py").write_text("")
        assert main(["scan", str(tmp_path), "--no-installed"]) == 0

    def test_scan_shadow_directory(self, tmp_path: Path) -> None:
        (tmp_path / "math.py").write_text("")
        assert main(["scan", str(tmp_path), "--no-installed"]) == 1

    def test_scan_json_output(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        (tmp_path / "json.py").write_text("")
        main(["scan", str(tmp_path), "--json", "--no-installed"])
        captured = capsys.readouterr()
        data = json.loads(captured.out)
        assert len(data) == 1
        assert data[0]["module"] == "json"
        assert data[0]["severity"] == "high"

    def test_json_flag_before_the_subcommand(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        (tmp_path / "json.py").write_text("")
        result = main(["--json", "scan", str(tmp_path), "--no-installed"])
        data = json.loads(capsys.readouterr().out)
        assert [entry["module"] for entry in data] == ["json"]
        assert result == 1

    def test_scan_nonexistent_path(self) -> None:
        assert main(["scan", "/nonexistent/path/xyz"]) == 2

    def test_scan_path_that_cannot_be_resolved_is_an_error_not_a_shadow(
        self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        # A symbolic link that points to itself, or a current folder that was deleted.
        def unresolvable(self: pathlib.Path, strict: bool = False) -> pathlib.Path:
            raise RuntimeError("Symlink loop from 'loop'")

        monkeypatch.setattr(pathlib.Path, "resolve", unresolvable)

        assert main(["scan", "loop"]) == 2
        assert "loop" in capsys.readouterr().err

    def test_scan_of_a_tree_too_deep_to_walk_is_an_error_not_a_shadow(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        with patch("pywho.cli.scan_path", side_effect=RecursionError("too deep")):
            assert main(["scan", str(tmp_path)]) == 2
        assert str(tmp_path) in capsys.readouterr().err


class TestCLIDoctor:
    """Test the doctor subcommand via CLI."""

    def test_doctor_reports_every_check(self, capsys: pytest.CaptureFixture[str]) -> None:
        main(["doctor", "--json"])
        data = json.loads(capsys.readouterr().out)
        assert {"venv", "commands", "packages"} <= {check["name"] for check in data}

    def test_exit_code_one_when_a_check_fails(self, capsys: pytest.CaptureFixture[str]) -> None:
        results = [
            CheckResult("venv", Status.FAIL, "wrong Python is running"),
            CheckResult("packages", Status.OK, "no duplicate packages"),
        ]
        with patch("pywho.cli.run_doctor", return_value=results):
            assert main(["doctor"]) == 1
        assert "[FAIL] wrong Python is running" in capsys.readouterr().out

    def test_warnings_alone_do_not_fail(self) -> None:
        results = [CheckResult("env-vars", Status.WARN, "PYTHONPATH is set")]
        with patch("pywho.cli.run_doctor", return_value=results):
            assert main(["doctor"]) == 0


class TestCLIPythonFlag:
    """Test running a command inside another interpreter with --python."""

    def test_report_comes_from_a_fresh_interpreter(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.syspath_prepend(str(tmp_path))  # only this process has it

        assert main(["--python", sys.executable, "--json", "--no-pip"]) == 0

        data = json.loads(capfd.readouterr().out)
        assert os.path.samefile(data["interpreter"]["executable"], sys.executable)
        assert str(tmp_path) not in data["paths"]["sys_path"]

    def test_environment_where_pywho_is_not_installed(
        self, tmp_path: Path, capfd: pytest.CaptureFixture[str]
    ) -> None:
        other_env = tmp_path / "other-env"
        venv.create(other_env, with_pip=False)

        assert main(["--python", str(other_env), "--json", "--packages"]) == 0

        data = json.loads(capfd.readouterr().out)
        assert os.path.samefile(data["paths"]["prefix"], other_env)
        assert data["venv"]["type"] == "venv"
        # Nothing from the environment pywho itself lives in may leak into the report.
        assert data["packages"] == []
        # Not the folder of sys.executable: without a virtual environment (CI) that is the
        # base Python, and Windows lists that folder on the sys.path of every environment.
        package_folder = os.path.dirname(pywho.__file__)
        own_folders = {
            package_folder,
            os.path.dirname(package_folder),
            sysconfig.get_path("purelib"),
        }
        for entry in data["paths"]["sys_path"]:
            assert not any(same_path(entry, folder) for folder in own_folders)

    def test_flag_after_the_subcommand(self, capfd: pytest.CaptureFixture[str]) -> None:
        assert main(["trace", "os", "--json", "--python", sys.executable]) == 0
        assert json.loads(capfd.readouterr().out)["module_name"] == "os"

    @pytest.mark.parametrize(
        "command", [["trace", "os"], ["scan", "."], ["doctor"], ["diff", "a.json", "b.json"]]
    )
    def test_flag_before_the_subcommand_is_used(
        self, command: list[str], capsys: pytest.CaptureFixture[str]
    ) -> None:
        # An interpreter that does not exist: only a run that used the flag can end this way.
        assert main(["--python", "/nonexistent/python-xyz", *command]) == 2
        assert "python-xyz" in capsys.readouterr().err

    def test_target_interpreter_sees_the_callers_environment(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.setenv("VIRTUAL_ENV", str(tmp_path / "activated-elsewhere"))

        assert main(["--python", sys.executable, "doctor", "--json"]) == 1

        data = json.loads(capfd.readouterr().out)
        assert [check["status"] for check in data if check["name"] == "venv"] == ["fail"]

    def test_target_interpreter_gets_the_path_of_the_users_shell(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen: dict[str, str] = {}

        def fake_call(command: list[str], env: dict[str, str]) -> int:
            seen.update(env)
            return 0

        monkeypatch.setattr("pywho.cli.shell_path", lambda: "PATH-OF-THE-SHELL")
        monkeypatch.setattr(subprocess, "call", fake_call)

        assert main(["--python", sys.executable]) == 0
        assert seen["PATH"] == "PATH-OF-THE-SHELL"

    def test_target_interpreter_writes_no_bytecode_for_pywho(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
    ) -> None:
        monkeypatch.delenv("PYTHONDONTWRITEBYTECODE", raising=False)
        monkeypatch.setenv("PYTHONPYCACHEPREFIX", str(tmp_path / "pyc"))

        assert main(["--python", sys.executable, "--json", "--no-pip"]) == 0

        assert [p for p in (tmp_path / "pyc").rglob("*.pyc") if "pywho" in p.parts] == []

    def test_python_older_than_3_10_is_refused(self) -> None:
        bootstrap = str(pathlib.Path(pywho.__file__).with_name("_bootstrap.py"))
        code = (
            "import runpy, sys; sys.version_info = (3, 9, 18, 'final', 0); "
            "runpy.run_path(sys.argv[1], run_name='__main__')"
        )

        result = subprocess.run(
            [sys.executable, "-c", code, bootstrap], capture_output=True, text=True, timeout=60
        )

        assert result.returncode == 2
        assert "needs Python 3.10 or newer; this interpreter is 3.9" in result.stderr

    def test_exit_code_of_the_command_is_kept(
        self, tmp_path: Path, capfd: pytest.CaptureFixture[str]
    ) -> None:
        (tmp_path / "math.py").write_text("")

        assert main(["--python", sys.executable, "scan", str(tmp_path), "--no-installed"]) == 1
        assert "shadows stdlib module 'math'" in capfd.readouterr().out

    def test_trace_in_another_interpreter_sees_the_project_folder(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
    ) -> None:
        (tmp_path / "colorsys.py").write_text("# shadow")
        monkeypatch.chdir(tmp_path)
        monkeypatch.setenv("NO_COLOR", "1")

        assert main(["--python", sys.executable, "trace", "colorsys"]) == 1
        assert "shadows stdlib module 'colorsys'" in capfd.readouterr().out

    def test_local_file_named_like_a_stdlib_module_does_not_break_pywho(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
    ) -> None:
        # pywho imports json itself; a project json.py must be reported, not imported.
        (tmp_path / "json.py").write_text("raise RuntimeError('the shadow was imported')")
        monkeypatch.chdir(tmp_path)

        assert main(["--python", sys.executable, "scan", ".", "--no-installed", "--json"]) == 1
        assert [entry["module"] for entry in json.loads(capfd.readouterr().out)] == ["json"]

    def test_tool_runner_folder_is_not_the_users_path(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
    ) -> None:
        # Under uvx, PATH starts with the tool's own environment. doctor in the target
        # must judge the user's PATH, where `python` here is a command that does not work.
        fake_command(tmp_path / "bin", "python", prints="this is not python")
        own = os.path.dirname(sys.executable)
        monkeypatch.setenv("PATH", os.pathsep.join([own, str(tmp_path / "bin")]))
        monkeypatch.setenv("UV", "/home/dev/.local/bin/uv")
        monkeypatch.delenv("VIRTUAL_ENV", raising=False)

        main(["--python", sys.executable, "doctor", "--json"])

        [commands] = [c for c in json.loads(capfd.readouterr().out) if c["name"] == "commands"]
        assert commands["status"] == "warn"
        assert any(str(tmp_path / "bin") in line for line in commands["details"])

    def test_unknown_interpreter_is_an_error(self, capsys: pytest.CaptureFixture[str]) -> None:
        assert main(["--python", "/nonexistent/python-xyz"]) == 2
        assert "python-xyz" in capsys.readouterr().err

    def test_interpreter_that_cannot_start_is_an_error(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        broken = tmp_path / ("python.exe" if os.name == "nt" else "python")
        broken.write_bytes(b"\x00 this is not a program")
        broken.chmod(0o755)

        assert main(["--python", str(broken)]) == 2
        assert str(broken) in capsys.readouterr().err

    def test_folder_that_is_not_an_environment_is_an_error(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert main(["--python", str(tmp_path)]) == 2
        assert str(tmp_path) in capsys.readouterr().err

    def test_command_name_wins_over_a_folder_of_the_same_name(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # A project with a "python" subfolder must not hide the `python` command.
        (tmp_path / "project" / "python").mkdir(parents=True)
        fake_command(tmp_path / "bin", "python", runs=sys.executable)
        monkeypatch.chdir(tmp_path / "project")
        monkeypatch.setenv("PATH", str(tmp_path / "bin"))

        found = _find_python("python")

        assert found is not None
        assert os.path.samefile(os.path.dirname(found), tmp_path / "bin")

    def test_name_that_is_a_folder_here_and_a_command_on_path_is_refused(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        # Neither guess is safe: the folder may have been planted by the project, and the
        # command may not be what the user meant. Ask instead of starting either.
        layout = ("Scripts", "python.exe") if os.name == "nt" else ("bin", "python")
        planted = (tmp_path / "project" / "python").joinpath(*layout)
        planted.parent.mkdir(parents=True)
        planted.write_text("")
        fake_command(tmp_path / "bin", "python", runs=sys.executable)
        monkeypatch.chdir(tmp_path / "project")
        monkeypatch.setenv("PATH", str(tmp_path / "bin"))

        assert main(["--python", "python", "--no-pip"]) == 2
        error = capsys.readouterr().err
        assert "folder" in error
        assert "PATH" in error

    def test_environment_folder_named_like_another_command_is_used(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # `env` is a usual name for a virtual environment, and /usr/bin/env is on every
        # Unix PATH. That command is no interpreter, so the folder is what the user means.
        layout = ("Scripts", "python.exe") if os.name == "nt" else ("bin", "python")
        interpreter = (tmp_path / "project" / "env").joinpath(*layout)
        interpreter.parent.mkdir(parents=True)
        interpreter.write_text("")
        fake_command(tmp_path / "bin", "env", prints="not a python")
        monkeypatch.chdir(tmp_path / "project")
        monkeypatch.setenv("PATH", str(tmp_path / "bin"))

        assert os.path.samefile(_find_python("env"), interpreter)

    @pytest.mark.parametrize(
        "layout",
        [("Scripts", "python.exe"), ("python.exe",)] if os.name == "nt" else [("bin", "python")],
    )
    def test_interpreter_is_found_inside_an_environment_folder(
        self, tmp_path: Path, layout: tuple[str, ...]
    ) -> None:
        interpreter = tmp_path.joinpath(*layout)
        interpreter.parent.mkdir(exist_ok=True)
        interpreter.write_text("")

        assert _find_python(str(tmp_path)) == str(interpreter)

    def test_relative_interpreter_path_is_made_absolute(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Windows refuses to start "env/Scripts/python.exe" as written when the hardening
        # variable NoDefaultCurrentDirectoryInExePath is set. A full path always starts.
        layout = ("Scripts", "python.exe") if os.name == "nt" else ("bin", "python")
        interpreter = (tmp_path / "env").joinpath(*layout)
        interpreter.parent.mkdir(parents=True)
        interpreter.write_text("")
        monkeypatch.chdir(tmp_path)

        found = _find_python("/".join(("env", *layout)))

        assert os.path.isabs(found)
        assert os.path.samefile(found, interpreter)


def _snapshot(folder: Path, name: str, version: str, encoding: str = "utf-8") -> str:
    """Save a minimal `pywho --json` snapshot and return its path."""
    path = folder / name
    path.write_text(json.dumps({"interpreter": {"version": version}}), encoding=encoding)
    return str(path)


class TestCLIDiff:
    """Test the diff subcommand via CLI."""

    def test_identical_snapshots_exit_zero(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        a = _snapshot(tmp_path, "a.json", "3.12.3")
        b = _snapshot(tmp_path, "b.json", "3.12.3")

        assert main(["diff", a, b]) == 0
        assert "No differences." in capsys.readouterr().out

    def test_different_snapshots_exit_one(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        a = _snapshot(tmp_path, "a.json", "3.12.3")
        b = _snapshot(tmp_path, "b.json", "3.11.9")

        assert main(["diff", a, b]) == 1
        assert "interpreter.version: 3.12.3 -> 3.11.9" in capsys.readouterr().out

    def test_json_output(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        a = _snapshot(tmp_path, "a.json", "3.12.3")
        b = _snapshot(tmp_path, "b.json", "3.11.9")

        assert main(["diff", a, b, "--json"]) == 1
        assert json.loads(capsys.readouterr().out)["fields"] == [
            {"name": "interpreter.version", "a": "3.12.3", "b": "3.11.9"}
        ]

    def test_snapshot_saved_by_windows_powershell_is_readable(self, tmp_path: Path) -> None:
        # `pywho --json > env.json` in Windows PowerShell writes UTF-16 with a byte-order mark.
        a = _snapshot(tmp_path, "a.json", "3.12.3", encoding="utf-16")
        b = _snapshot(tmp_path, "b.json", "3.12.3", encoding="utf-8-sig")

        assert main(["diff", a, b]) == 0

    def test_missing_file_is_an_error(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        a = _snapshot(tmp_path, "a.json", "3.12.3")

        assert main(["diff", a, str(tmp_path / "nope.json")]) == 2
        assert "nope.json" in capsys.readouterr().err

    @pytest.mark.parametrize(
        "content", ["not json at all", '{"hello": "world"}', "[1, 2]", "[" * 200_000]
    )
    def test_file_that_is_not_a_snapshot_is_an_error(
        self, tmp_path: Path, capsys: pytest.CaptureFixture[str], content: str
    ) -> None:
        a = _snapshot(tmp_path, "a.json", "3.12.3")
        bad = tmp_path / "bad.json"
        bad.write_text(content)

        assert main(["diff", a, str(bad)]) == 2
        assert "bad.json" in capsys.readouterr().err
