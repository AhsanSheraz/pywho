"""Core environment inspection engine."""

from __future__ import annotations

import contextlib
import os
import site
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path

from pywho._metadata import read_headers
from pywho._paths import same_path


@dataclass(frozen=True)
class PackageInfo:
    """Metadata for an installed package."""

    name: str
    version: str
    location: str


@dataclass(frozen=True)
class VenvInfo:
    """Virtual environment details."""

    is_active: bool
    type: str  # "venv", "virtualenv", "conda", "poetry", "pipenv", "uv", "none"
    path: str | None
    prompt: str | None


@dataclass(frozen=True)
class EnvironmentReport:
    """Complete snapshot of the current Python environment."""

    # Interpreter
    executable: str
    version: str
    version_info: str
    implementation: str
    compiler: str
    architecture: str
    build_date: str

    # Platform
    platform_system: str
    platform_release: str
    platform_machine: str

    # Virtual environment
    venv: VenvInfo

    # Paths
    prefix: str
    base_prefix: str
    exec_prefix: str
    sys_path: list[str]
    site_packages: list[str]

    # Package manager hints
    package_manager: str
    pip_version: str | None

    # Installed packages (top-level only for speed)
    packages: list[PackageInfo] = field(default_factory=list)
    # False when the package list was skipped; an empty list alone cannot say that
    packages_listed: bool = True

    def to_dict(self) -> dict[str, object]:
        """Serialize to a plain dictionary for JSON output."""
        return {
            "interpreter": {
                "executable": self.executable,
                "version": self.version,
                "version_info": self.version_info,
                "implementation": self.implementation,
                "compiler": self.compiler,
                "architecture": self.architecture,
                "build_date": self.build_date,
            },
            "platform": {
                "system": self.platform_system,
                "release": self.platform_release,
                "machine": self.platform_machine,
            },
            "venv": {
                "is_active": self.venv.is_active,
                "type": self.venv.type,
                "path": self.venv.path,
                "prompt": self.venv.prompt,
            },
            "paths": {
                "prefix": self.prefix,
                "base_prefix": self.base_prefix,
                "exec_prefix": self.exec_prefix,
                "sys_path": self.sys_path,
                "site_packages": self.site_packages,
            },
            "package_manager": self.package_manager,
            "pip_version": self.pip_version,
            "packages": [
                {"name": p.name, "version": p.version, "location": p.location}
                for p in self.packages
            ],
            "packages_listed": self.packages_listed,
        }


def _detect_venv() -> VenvInfo:
    """Detect virtual environment type and details."""
    if sys.prefix == sys.base_prefix:
        # A conda environment is a full Python install marked by a conda-meta folder.
        # CONDA_DEFAULT_ENV alone proves nothing: it stays set while another Python runs.
        if (Path(sys.prefix) / "conda-meta").is_dir():
            name = Path(sys.prefix).name
            if same_path(os.environ.get("CONDA_PREFIX"), sys.prefix):
                name = os.environ.get("CONDA_DEFAULT_ENV") or name
            return VenvInfo(is_active=True, type="conda", path=sys.prefix, prompt=name)
        return VenvInfo(is_active=False, type="none", path=None, prompt=None)

    venv_path = sys.prefix
    venv_type = "venv"
    prompt = Path(venv_path).name

    # pyvenv.cfg names the tool that made the venv: uv writes "uv = <version>",
    # virtualenv 20+ writes "virtualenv = <version>".
    with contextlib.suppress(OSError):
        cfg_text = (Path(venv_path) / "pyvenv.cfg").read_text(encoding="utf-8", errors="replace")
        for line in cfg_text.splitlines():
            key, _, value = line.partition("=")
            key, value = key.strip(), value.strip().strip("'\"")
            if key in ("uv", "virtualenv"):
                venv_type = key
            elif key == "prompt" and value:
                prompt = value

    # pipenv and poetry set a marker in the shell they spawn for their venv.
    if os.environ.get("PIPENV_ACTIVE") == "1":
        venv_type = "pipenv"
    elif os.environ.get("POETRY_ACTIVE") == "1":
        venv_type = "poetry"

    return VenvInfo(
        is_active=True,
        type=venv_type,
        path=venv_path,
        prompt=prompt,
    )


def _get_site_packages() -> list[str]:
    """Return active site-packages directories."""
    dirs: list[str] = []
    with contextlib.suppress(AttributeError):
        dirs.extend(site.getsitepackages())
    user_site = site.getusersitepackages()
    # Python ignores the user site inside a virtual environment; the folder can still exist.
    if site.ENABLE_USER_SITE and isinstance(user_site, str) and os.path.isdir(user_site):
        dirs.append(user_site)
    return dirs


def _detect_package_manager(venv_type: str) -> str:
    """Best-effort guess at the tool managing this environment."""
    if venv_type in ("conda", "pipenv", "poetry", "uv"):
        return venv_type

    # pyenv keeps its interpreters under a ".pyenv" (Windows: "pyenv-win") folder
    if {".pyenv", "pyenv", "pyenv-win"} & set(Path(sys.executable).parts):
        return "pyenv"

    return "pip"


def _get_pip_version() -> str | None:
    """Version of the pip installed for this interpreter, read from its metadata."""
    # Slow to import, so it is loaded only by the functions that need it: trace, scan
    # and diff then start without paying for it.
    import importlib.metadata

    # The first folder that states a version wins. A pip-*.dist-info left without
    # metadata by a failed upgrade is passed over instead of hiding the working pip.
    for dist in importlib.metadata.distributions(name="pip"):
        version = read_headers(dist).get("version")
        if version:
            return version[0]
    return None


def _get_installed_packages() -> list[PackageInfo]:
    """List installed packages using importlib.metadata."""
    import importlib.metadata

    try:
        packages: list[PackageInfo] = []
        seen = set()
        for dist in importlib.metadata.distributions():
            headers = read_headers(dist)
            # A failed uninstall can leave a *.dist-info folder with no metadata in it.
            if "name" not in headers or headers["name"][0] in seen:
                continue
            name = headers["name"][0]
            seen.add(name)
            version = headers.get("version", ["unknown"])[0]
            location = str(dist.locate_file(""))
            packages.append(PackageInfo(name=name, version=version, location=location))

        packages.sort(key=lambda p: p.name.lower())
        return packages
    except OSError:
        return []


def inspect_environment(
    *, include_packages: bool = True, include_pip: bool = True
) -> EnvironmentReport:
    """
    Inspect the current Python environment and return a structured report.

    Args:
        include_packages: Whether to list installed packages (slightly slower).
        include_pip: Whether to detect the pip version.

    Returns:
        EnvironmentReport with all environment details.
    """
    import platform  # only this report needs it

    venv = _detect_venv()
    # Extract build info: "3.11.15 (main, Mar 3 2026, 15:47:15)" -> "main, Mar 3 2026, 15:47:15"
    build_info = ""
    if "(" in sys.version:
        # Take only the first parenthesized group
        after_paren = sys.version.split("(", 1)[1]
        build_info = after_paren.split(")")[0].strip()

    return EnvironmentReport(
        executable=sys.executable,
        version=platform.python_version(),
        version_info=f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
        implementation=platform.python_implementation(),
        compiler=platform.python_compiler(),
        architecture=f"{struct.calcsize('P') * 8}-bit",
        build_date=build_info,
        platform_system=platform.system(),
        platform_release=platform.release(),
        platform_machine=platform.machine(),
        venv=venv,
        prefix=sys.prefix,
        base_prefix=sys.base_prefix,
        exec_prefix=sys.exec_prefix,
        sys_path=sys.path.copy(),
        site_packages=_get_site_packages(),
        package_manager=_detect_package_manager(venv.type),
        pip_version=_get_pip_version() if include_pip else None,
        packages=_get_installed_packages() if include_packages else [],
        packages_listed=include_packages,
    )
