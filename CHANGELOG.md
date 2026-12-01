# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/), and this project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.4.0] - 2026-12-01

### Added

- `pywho doctor`: health checks for the usual setup problems — an activated virtual environment that is not the running Python, `pip` and `python` from different environments, `PYTHONPATH` / `PYTHONHOME` overrides, missing `sys.path` entries, packages installed in two versions, package folders without metadata, stale `.pth` files, and externally managed Pythons (PEP 668). Exit code 1 when a check fails. `--json` output and a `run_doctor()` API returning `CheckResult` objects.
- `pywho diff A B`: compare two snapshots made with `pywho --json --packages`. Shows differing environment fields and packages, ignores folder paths, and reads the UTF-16 files Windows PowerShell writes. `--json` output and a `diff_reports()` API returning `EnvDiff`.
- `--python PATH` on every command: run inside another interpreter, a command on PATH, or a virtual environment folder. pywho does not need to be installed there, so one global install (`uvx pywho --python .venv`) can inspect any project.
- `pywho trace` names the installed package a module belongs to, the tool that installed it, and the packages that require it (`TraceReport.provided_by`).
- `trace_import(..., from_folder=...)` traces as a program started in that folder would.
- `TraceReport.error`, `PathSearchEntry.index` and `ShadowResult.to_dict()`.
- Snapshots record whether they were made with `--packages` (`packages_listed`), so `pywho diff` can tell an environment with nothing installed from a snapshot without a package list.

### Security

- File and folder names, snapshot values and package metadata are printed with control characters escaped. A crafted name can no longer move the cursor and rewrite or hide lines of a report.
- `python`, `pip` and a `--python` name are looked up in the `PATH` folders only. On Windows a file of that name in the current folder is no longer picked up; write `./python.exe` to run one. A `--python` name that starts with `py` and is both a folder here and a command on `PATH` is refused instead of guessed.
- `pywho trace pkg.sub` no longer leaves `__pycache__` folders in the traced project.

### Changed

- `pywho trace` resolves a module the way a fresh interpreter would. Modules pywho itself has loaded no longer influence the result, and the `Cached` line is gone from the text output (`is_cached` stays in the JSON output and the API).
- Search-order numbers in `pywho trace` are the real positions in `sys.path`.
- Frozen stdlib modules such as `os` and `os.path` resolve to their source file and are labelled `stdlib`.
- conda is detected by the `conda-meta` folder instead of the `CONDA_DEFAULT_ENV` variable, so a virtual environment on top of conda is reported as that virtual environment. The pipenv marker counts only inside a virtual environment.
- virtualenv is detected from `virtualenv = ...` in `pyvenv.cfg`. The old `orig-prefix.txt` check never matched on a supported Python.
- The pip version is read from installed metadata instead of running `python -m pip --version`, which removes a whole extra interpreter start from every `pywho` run.
- Installed packages are listed about six times faster (the metadata headers are read directly instead of parsing every description).
- `pywho scan` looks for installed packages in `site-packages` folders only, and skips files whose name cannot be imported.
- Colors are used only when stdout is a terminal. `WT_SESSION` and `ANSICON` no longer force color into redirected output, and empty `NO_COLOR` / `FORCE_COLOR` values are ignored.
- The version has a single source, `pywho.__version__`.

### Fixed

- `pywho trace` missed shadows in the current folder when run as the installed `pywho` command.
- Crash on a package folder without metadata (`AttributeError: 'NoneType' object has no attribute 'lower'`). On Python 3.15 the package list came back empty instead.
- `pywho scan` reported project files as shadowing themselves under `python -m pywho` or with an editable install.
- A local file that hides a stdlib module was labelled `stdlib`.
- `pywho trace pkg.sub` crashed when importing `pkg` raised, and relative names such as `.foo` crashed.
- `--json` given before a subcommand (`pywho --json scan .`) was ignored.
- `pywho trace pkg.sub --json` was not valid JSON when `pkg` printed something while being imported; such output now goes to stderr.
- `pywho scan` ended in a traceback with exit code 1 ("shadows found") for a path that cannot be used: a deleted current folder, a link that points to itself, or folders nested too deep. These are errors with exit code 2 now.
- The package `location` pointed one folder above `site-packages`.
- A local file shadowing a package installed in `dist-packages` (Debian, Ubuntu) was not reported.
- Namespace packages were shown as `NOT FOUND`.
- The report listed the user site-packages folder inside a virtual environment, where Python does not use it.
- `pywho --version` reported 0.3.3 in the 0.3.4 release.
- `python -m pywho` imported project files named like the modules pywho itself uses (`json.py`, `enum.py`) and crashed in exactly the folders it is meant to diagnose. It now keeps the current folder out of its own imports; as a result the report's `sys.path` no longer starts with that folder in module mode.
- pyenv detection matched any path that merely contained "pyenv".
- Redirected or piped output failed with `UnicodeEncodeError` when a path had characters the output encoding cannot show (typical on Windows). Such characters are now written as escapes.

### Removed

- The dead Python 3.9 stdlib fallback list (`pywho._stdlib`).
- `MANIFEST.in` (hatchling never read it) and the second docs deployment to GitHub Pages; the docs live on Read the Docs.
- The unused `[tool.ruff]` block in `pyproject.toml`. `ruff.toml` is the only lint configuration and now targets Python 3.10.

## [0.3.4] - 2026-10-18

### Added

- Python 3.15 support, including a CI test matrix entry.

### Changed

- Dropped Python 3.9 support; the minimum supported version is now Python 3.10.

### Fixed

- Skip pip version detection when `--no-pip` is passed. Thanks to [@GreedyC](https://github.com/GreedyC) ([#68](https://github.com/AhsanSheraz/pywho/pull/68)).

## [0.3.3] - 2026-03-22

### Changed

- Replaced `uvx pywho` recommendation with caveat about ephemeral environments
- Re-release to include updated README on PyPI

## [0.3.2] - 2026-03-22

### Fixed

- Respect `NO_COLOR` / `FORCE_COLOR` environment variables (https://no-color.org/)
- Cache `supports_color()` with `lru_cache` to avoid redundant syscalls
- Replace private `dist._path` with public `dist.locate_file()` API
- Narrow bare `except Exception` to `(ImportError, StopIteration, OSError)`
- Complete Python 3.9 stdlib fallback (100 to 205 modules)
- Eliminate redundant `pyvenv.cfg` read in `_detect_package_manager()`
- Add explicit `encoding="utf-8"` for `pyvenv.cfg` reads
- Add `if __name__ == "__main__"` guard to `__main__.py`

### Changed

- Extract duplicated `_get_stdlib_names()` to shared `_stdlib.py` module
- Use `frozenset` for `_EXCLUDE_DIRS` and `_IGNORE_NAMES` constants
- Upgrade classifier to `Development Status :: 5 - Production/Stable`

## [0.3.1] - 2026-03-15

### Added

- Release workflow: publish to PyPI automatically on GitHub Release creation
- 95% minimum test coverage enforced in CI
- Comprehensive test suite: 131 tests with 97% coverage
- Tests for all venv types (conda, pipenv, virtualenv, uv, poetry)
- Cross-platform test fixes for Windows and Python 3.9

## [0.3.0] - 2026-03-15

### Added

- `pywho scan` subcommand for project-wide shadow detection
- Scans directory trees for `.py` files that shadow stdlib or installed packages
- Severity levels: HIGH (stdlib) and MEDIUM (installed)
- `--no-installed` flag to check stdlib only
- `--json` flag for machine-readable output
- `scan_path()` Python API with `ShadowResult` dataclass
- Smart exclusions: skips .venv, __pycache__, node_modules, dist, build, etc.
- Ignores common non-module files: setup.py, conftest.py, manage.py

## [0.2.0] - 2026-03-15

### Added

- `pywho trace <module>` subcommand for import resolution tracing
- Shows where an import resolves and the full sys.path search order
- Shadow detection: warns when local files shadow stdlib or installed packages
- `--verbose` flag for full sys.path search log
- `--json` flag for trace output
- `trace_import()` Python API with `TraceReport` dataclass
- New docs pages for the trace feature

## [0.1.0] - 2026-03-15

### Added

- Initial release
- Core environment inspection: interpreter, platform, venv, paths, packages
- Virtual environment detection: venv, virtualenv, uv, conda, poetry, pipenv
- Package manager detection: pip, uv, conda, poetry, pipenv, pyenv
- CLI with `--json`, `--packages`, and `--no-pip` flags
- `python -m pywho` support
- Cross-platform support: Linux, macOS, Windows
- Python 3.9 - 3.14 support
- Typed (py.typed marker)
