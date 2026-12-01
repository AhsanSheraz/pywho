"""Tests for the core environment inspector."""

from __future__ import annotations

import os
import platform
import site
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

from pywho.inspector import (
    EnvironmentReport,
    PackageInfo,
    VenvInfo,
    _detect_package_manager,
    _detect_venv,
    _get_installed_packages,
    _get_pip_version,
    _get_site_packages,
    inspect_environment,
)

_ENV_MARKERS = ("CONDA_DEFAULT_ENV", "CONDA_PREFIX", "PIPENV_ACTIVE", "POETRY_ACTIVE")


def _detect(prefix: Path | str, base_prefix: Path | str, **env: str) -> VenvInfo:
    """Run _detect_venv as if Python lived in *prefix*, with only *env* tool markers set."""
    clean = {k: v for k, v in os.environ.items() if k not in _ENV_MARKERS}
    with (
        patch.dict(os.environ, {**clean, **env}, clear=True),
        patch.object(sys, "prefix", str(prefix)),
        patch.object(sys, "base_prefix", str(base_prefix)),
    ):
        return _detect_venv()


def _make_venv(path: Path, cfg: str = "home = /usr/bin\n") -> Path:
    path.mkdir(parents=True)
    (path / "pyvenv.cfg").write_text(cfg)
    return path


class TestInspectEnvironment:
    """Test the main inspection function."""

    def test_returns_report(self) -> None:
        report = inspect_environment(include_packages=False)
        assert isinstance(report, EnvironmentReport)

    def test_executable_matches_sys(self) -> None:
        report = inspect_environment(include_packages=False)
        assert report.executable == sys.executable

    def test_version_matches_platform(self) -> None:
        report = inspect_environment(include_packages=False)
        assert report.version == platform.python_version()

    def test_implementation(self) -> None:
        report = inspect_environment(include_packages=False)
        assert report.implementation == platform.python_implementation()

    def test_platform_system(self) -> None:
        report = inspect_environment(include_packages=False)
        assert report.platform_system == platform.system()

    def test_prefix_matches_sys(self) -> None:
        report = inspect_environment(include_packages=False)
        assert report.prefix == sys.prefix

    def test_base_prefix_matches_sys(self) -> None:
        report = inspect_environment(include_packages=False)
        assert report.base_prefix == sys.base_prefix

    def test_sys_path_is_list(self) -> None:
        report = inspect_environment(include_packages=False)
        assert isinstance(report.sys_path, list)
        assert len(report.sys_path) > 0

    def test_site_packages_is_list(self) -> None:
        report = inspect_environment(include_packages=False)
        assert isinstance(report.site_packages, list)

    def test_architecture_format(self) -> None:
        report = inspect_environment(include_packages=False)
        assert report.architecture in ("32-bit", "64-bit")

    def test_packages_included_when_requested(self) -> None:
        report = inspect_environment(include_packages=True)
        assert len(report.packages) > 0
        names = {p.name.lower() for p in report.packages}
        assert "pytest" in names

    def test_packages_empty_when_not_requested(self) -> None:
        report = inspect_environment(include_packages=False)
        assert report.packages == []

    @pytest.mark.parametrize("include", [True, False])
    def test_snapshot_records_whether_packages_were_listed(self, include: bool) -> None:
        # Lets `pywho diff` tell "nothing installed" from "not collected".
        report = inspect_environment(include_packages=include, include_pip=False)
        assert report.to_dict()["packages_listed"] is include

    def test_packages_included_by_default(self) -> None:
        report = inspect_environment()
        assert len(report.packages) > 0

    def test_pip_version_skipped_when_not_requested(self) -> None:
        report = inspect_environment(include_packages=False, include_pip=False)
        assert report.pip_version is None


class TestVenvDetection:
    """Test virtual environment detection."""

    def test_detects_venv_status(self) -> None:
        venv = _detect_venv()
        assert isinstance(venv, VenvInfo)
        assert isinstance(venv.is_active, bool)

    def test_venv_type_is_string(self) -> None:
        venv = _detect_venv()
        assert venv.type in ("venv", "virtualenv", "conda", "poetry", "pipenv", "uv", "none")

    def test_no_venv_when_prefix_equals_base(self, tmp_path: Path) -> None:
        venv = _detect(tmp_path, tmp_path)
        assert venv == VenvInfo(is_active=False, type="none", path=None, prompt=None)

    def test_plain_venv(self, tmp_path: Path) -> None:
        fake = _make_venv(tmp_path / "myenv")
        venv = _detect(fake, "/usr")
        assert venv == VenvInfo(is_active=True, type="venv", path=str(fake), prompt="myenv")

    def test_conda_environment(self, tmp_path: Path) -> None:
        (tmp_path / "conda-meta").mkdir()
        venv = _detect(tmp_path, tmp_path, CONDA_DEFAULT_ENV="base", CONDA_PREFIX=str(tmp_path))
        assert venv == VenvInfo(is_active=True, type="conda", path=str(tmp_path), prompt="base")

    def test_conda_python_run_without_activating_its_environment(self, tmp_path: Path) -> None:
        env_dir = tmp_path / "envs" / "science"
        (env_dir / "conda-meta").mkdir(parents=True)
        # Another conda environment ("base") is the activated one.
        venv = _detect(env_dir, env_dir, CONDA_DEFAULT_ENV="base", CONDA_PREFIX="/opt/conda")
        assert venv == VenvInfo(is_active=True, type="conda", path=str(env_dir), prompt="science")

    def test_venv_on_top_of_conda_reports_the_venv(self, tmp_path: Path) -> None:
        fake = _make_venv(tmp_path / "venv", "home = /opt/conda/bin\n")
        venv = _detect(fake, "/opt/conda", CONDA_DEFAULT_ENV="base", CONDA_PREFIX="/opt/conda")
        assert venv == VenvInfo(is_active=True, type="venv", path=str(fake), prompt="venv")

    def test_conda_variable_without_conda_python_is_ignored(self, tmp_path: Path) -> None:
        venv = _detect(tmp_path, tmp_path, CONDA_DEFAULT_ENV="base", CONDA_PREFIX="/opt/conda")
        assert venv.type == "none"

    def test_pipenv_detection(self, tmp_path: Path) -> None:
        fake = _make_venv(tmp_path / "project-a1B2c3")
        venv = _detect(fake, "/usr", PIPENV_ACTIVE="1")
        assert venv.type == "pipenv"
        assert venv.is_active is True

    def test_pipenv_variable_outside_a_venv_is_ignored(self, tmp_path: Path) -> None:
        venv = _detect(tmp_path, tmp_path, PIPENV_ACTIVE="1")
        assert venv.type == "none"

    def test_virtualenv_detected_from_pyvenv_cfg(self, tmp_path: Path) -> None:
        cfg = "home = /usr/bin\nimplementation = CPython\nvirtualenv = 20.26.0\n"
        fake = _make_venv(tmp_path / "fakevenv", cfg)
        venv = _detect(fake, "/usr")
        assert venv.type == "virtualenv"
        assert venv.is_active is True

    def test_uv_venv_detection(self, tmp_path: Path) -> None:
        fake = _make_venv(tmp_path / "uvvenv", "home = /usr/bin\nuv = 0.1.0\nprompt = myproject\n")
        venv = _detect(fake, "/usr")
        assert venv.type == "uv"
        assert venv.prompt == "myproject"

    def test_uv_venv_with_empty_prompt(self, tmp_path: Path) -> None:
        fake = _make_venv(tmp_path / "uvvenv2", "home = /usr/bin\nuv = 0.1.0\nprompt = \n")
        venv = _detect(fake, "/usr")
        assert venv.type == "uv"
        assert venv.prompt == "uvvenv2"

    def test_quoted_prompt_is_unquoted(self, tmp_path: Path) -> None:
        fake = _make_venv(tmp_path / "quoted", "home = /usr/bin\nprompt = 'my project'\n")
        assert _detect(fake, "/usr").prompt == "my project"

    def test_poetry_venv_detection(self, tmp_path: Path) -> None:
        fake = _make_venv(tmp_path / "poetryvenv")
        venv = _detect(fake, "/usr", POETRY_ACTIVE="1")
        assert venv.type == "poetry"

    def test_pyvenv_cfg_read_error(self, tmp_path: Path) -> None:
        fake = _make_venv(tmp_path / "badvenv")
        with patch.object(Path, "read_text", side_effect=OSError("permission denied")):
            venv = _detect(fake, "/usr")
        assert venv == VenvInfo(is_active=True, type="venv", path=str(fake), prompt="badvenv")


class TestSitePackages:
    """Test site-packages detection."""

    def test_returns_list(self) -> None:
        result = _get_site_packages()
        assert isinstance(result, list)

    def test_no_getsitepackages_attribute(self) -> None:
        with patch.object(site, "getsitepackages", side_effect=AttributeError):
            result = _get_site_packages()
            assert isinstance(result, list)

    def test_user_site_nonexistent_directory(self) -> None:
        with patch.object(site, "getusersitepackages", return_value="/nonexistent/path"):
            result = _get_site_packages()
            assert isinstance(result, list)

    def test_user_site_that_python_does_not_use_is_left_out(self, tmp_path: Path) -> None:
        # In a virtual environment the folder can exist while Python ignores it.
        with (
            patch.object(site, "getusersitepackages", return_value=str(tmp_path)),
            patch.object(site, "ENABLE_USER_SITE", False),
        ):
            assert str(tmp_path) not in _get_site_packages()

    def test_user_site_that_python_uses_is_listed(self, tmp_path: Path) -> None:
        with (
            patch.object(site, "getusersitepackages", return_value=str(tmp_path)),
            patch.object(site, "ENABLE_USER_SITE", True),
        ):
            assert str(tmp_path) in _get_site_packages()


class TestPackageManager:
    """Test package manager detection."""

    @pytest.mark.parametrize("venv_type", ["conda", "pipenv", "poetry", "uv"])
    def test_environment_tool_is_the_manager(self, venv_type: str) -> None:
        with patch.object(sys, "executable", "/usr/bin/python"):
            assert _detect_package_manager(venv_type) == venv_type

    @pytest.mark.parametrize("venv_type", ["venv", "virtualenv", "none"])
    def test_plain_environment_uses_pip(self, venv_type: str) -> None:
        with patch.object(sys, "executable", "/usr/bin/python"):
            assert _detect_package_manager(venv_type) == "pip"

    def test_conda_variable_alone_does_not_make_conda_the_manager(self) -> None:
        with (
            patch.dict(os.environ, {"CONDA_DEFAULT_ENV": "base"}),
            patch.object(sys, "executable", "/usr/bin/python"),
        ):
            assert _detect_package_manager("venv") == "pip"

    def test_pyenv_manager(self) -> None:
        with patch.object(sys, "executable", "/home/user/.pyenv/shims/python"):
            assert _detect_package_manager("none") == "pyenv"

    def test_pyenv_inside_a_folder_name_is_not_pyenv(self) -> None:
        with patch.object(sys, "executable", "/home/pyenvfan/project/bin/python"):
            assert _detect_package_manager("none") == "pip"


class TestPipVersion:
    """Test pip version detection."""

    def test_reads_version_from_installed_metadata(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        info = tmp_path / "pip-99.1.dist-info"
        info.mkdir()
        (info / "METADATA").write_text("Metadata-Version: 2.1\nName: pip\nVersion: 99.1\n")
        monkeypatch.syspath_prepend(str(tmp_path))
        assert _get_pip_version() == "99.1"

    def test_pip_folder_without_metadata_does_not_hide_the_real_pip(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # A failed upgrade leaves an empty pip-*.dist-info next to the working one.
        (tmp_path / "pip-23.0.dist-info").mkdir()
        good = tmp_path / "pip-24.0.dist-info"
        good.mkdir()
        (good / "METADATA").write_text("Metadata-Version: 2.1\nName: pip\nVersion: 24.0\n")
        monkeypatch.syspath_prepend(str(tmp_path))

        assert _get_pip_version() == "24.0"

    def test_none_when_pip_is_not_installed(self, monkeypatch: pytest.MonkeyPatch) -> None:
        without_site = [
            p for p in sys.path if "site-packages" not in p and "dist-packages" not in p
        ]
        monkeypatch.setattr(sys, "path", without_site)
        assert _get_pip_version() is None


class TestInstalledPackages:
    """Test installed packages listing."""

    def test_returns_sorted_list(self) -> None:
        pkgs = _get_installed_packages()
        assert isinstance(pkgs, list)
        if len(pkgs) > 1:
            names = [p.name.lower() for p in pkgs]
            assert names == sorted(names)

    def test_handles_exception(self) -> None:
        with patch("importlib.metadata.distributions", side_effect=OSError("boom")):
            assert _get_installed_packages() == []

    def test_package_folder_without_metadata_is_skipped(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # A failed uninstall leaves an empty *.dist-info folder behind.
        (tmp_path / "broken-1.0.dist-info").mkdir()
        monkeypatch.syspath_prepend(str(tmp_path))
        pkgs = _get_installed_packages()
        assert pkgs, "the real packages must still be listed"
        assert all(p.name and p.version for p in pkgs)

    def test_location_is_the_folder_that_holds_the_package(self) -> None:
        pkgs = {p.name.lower(): p for p in _get_installed_packages()}
        assert (Path(pkgs["pytest"].location) / "pytest" / "__init__.py").is_file()


class TestToDict:
    """Test serialization."""

    def test_to_dict_structure(self) -> None:
        report = inspect_environment(include_packages=False)
        d = report.to_dict()
        assert "interpreter" in d
        assert "platform" in d
        assert "venv" in d
        assert "paths" in d
        assert "package_manager" in d

    def test_to_dict_interpreter_fields(self) -> None:
        report = inspect_environment(include_packages=False)
        d = report.to_dict()
        interp = d["interpreter"]
        assert isinstance(interp, dict)
        assert "executable" in interp
        assert "version" in interp
        assert "implementation" in interp

    def test_to_dict_json_serializable(self) -> None:
        import json

        report = inspect_environment(include_packages=True)
        d = report.to_dict()
        json_str = json.dumps(d)
        assert isinstance(json_str, str)


class TestPackageInfo:
    """Test the PackageInfo dataclass."""

    def test_creation(self) -> None:
        p = PackageInfo(name="foo", version="1.0.0", location="/path")
        assert p.name == "foo"
        assert p.version == "1.0.0"
        assert p.location == "/path"

    def test_frozen(self) -> None:
        p = PackageInfo(name="foo", version="1.0.0", location="/path")
        with pytest.raises(AttributeError):
            p.name = "bar"  # type: ignore[misc]
