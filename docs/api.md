# API Reference

## `inspect_environment`

```python
from pywho import inspect_environment

report = inspect_environment(include_packages=True, include_pip=True)
```

**Parameters (keyword-only):**

| Name | Type | Default | Description |
|------|------|---------|-------------|
| `include_packages` | `bool` | `True` | Whether to list installed packages. Set to `False` for faster output. |
| `include_pip` | `bool` | `True` | Whether to report the pip version. |

**Returns:** `EnvironmentReport`

---

## `EnvironmentReport`

Frozen dataclass containing the full environment snapshot.

### Interpreter fields

| Field | Type | Description |
|-------|------|-------------|
| `executable` | `str` | Path to the Python executable |
| `version` | `str` | Python version string (e.g., `"3.12.3"`) |
| `version_info` | `str` | Major.minor.micro version |
| `implementation` | `str` | Python implementation (e.g., `"CPython"`) |
| `compiler` | `str` | Compiler used to build Python |
| `architecture` | `str` | `"64-bit"` or `"32-bit"` |
| `build_date` | `str` | Build info string |

### Platform fields

| Field | Type | Description |
|-------|------|-------------|
| `platform_system` | `str` | OS name (e.g., `"Darwin"`, `"Linux"`, `"Windows"`) |
| `platform_release` | `str` | OS release version |
| `platform_machine` | `str` | Machine architecture (e.g., `"arm64"`, `"x86_64"`) |

### Virtual environment

| Field | Type | Description |
|-------|------|-------------|
| `venv` | `VenvInfo` | Virtual environment details |

### Path fields

| Field | Type | Description |
|-------|------|-------------|
| `prefix` | `str` | `sys.prefix` |
| `base_prefix` | `str` | `sys.base_prefix` |
| `exec_prefix` | `str` | `sys.exec_prefix` |
| `sys_path` | `list[str]` | Copy of `sys.path` |
| `site_packages` | `list[str]` | Active site-packages directories |

### Package management

| Field | Type | Description |
|-------|------|-------------|
| `package_manager` | `str` | Detected package manager |
| `pip_version` | <code>str &#124; None</code> | pip version if pip is installed in this environment |
| `packages` | `list[PackageInfo]` | Installed packages (if requested) |
| `packages_listed` | `bool` | `False` when the package list was skipped (`include_packages=False`) |

### Methods

#### `to_dict() -> dict`

Returns a JSON-serializable dictionary of the full report. This is what `pywho --json` prints and what `diff_reports` compares.

---

## `VenvInfo`

Frozen dataclass for virtual environment details.

| Field | Type | Description |
|-------|------|-------------|
| `is_active` | `bool` | Whether Python is running from a virtual or conda environment |
| `type` | `str` | One of: `"venv"`, `"virtualenv"`, `"uv"`, `"conda"`, `"poetry"`, `"pipenv"`, `"none"` |
| `path` | <code>str &#124; None</code> | Path to the virtual environment |
| `prompt` | <code>str &#124; None</code> | Venv prompt name |

---

## `PackageInfo`

Frozen dataclass for an installed package.

| Field | Type | Description |
|-------|------|-------------|
| `name` | `str` | Package name |
| `version` | `str` | Installed version |
| `location` | `str` | The folder the package is installed in (its `site-packages`) |

---

## `trace_import`

```python
from pywho import trace_import

report = trace_import("requests", verbose=False, from_folder=None)
```

**Parameters:**

| Name | Type | Default | Description |
|------|------|---------|-------------|
| `module_name` | `str` | *(required)* | Module to trace (e.g., `"requests"`, `"os.path"`) |
| `verbose` | `bool` | `False` | Include all sys.path entries in search log (keyword-only) |
| `from_folder` | <code>str &#124; None</code> | `None` | Trace as a program started in this folder would: the folder is searched first (keyword-only) |

**Returns:** `TraceReport`

A top-level name is looked up without importing it. A dotted name imports its parent package first, as Python would. `trace_import` never raises for a module that cannot be found or imported; see `TraceReport.error`.

Without `from_folder` the lookup uses `sys.path` as it is. The `pywho trace` command passes the current folder as `from_folder`, the way Python puts a script's folder first. `sys.path` is back to what it was when the function returns.

---

## `TraceReport`

Frozen dataclass containing the full import resolution trace.

| Field | Type | Description |
|-------|------|-------------|
| `module_name` | `str` | The module that was traced |
| `resolved_path` | <code>str &#124; None</code> | File the import resolves to; the folder for a namespace package; `None` if not found |
| `module_type` | `ModuleType` | Classification: `STDLIB`, `THIRD_PARTY`, `LOCAL`, `BUILTIN`, `FROZEN`, `NOT_FOUND` |
| `is_package` | `bool` | Whether the module is a package |
| `is_cached` | `bool` | Whether the module was already in `sys.modules` of the calling process |
| `submodule_of` | <code>str &#124; None</code> | Parent module name for dotted imports (e.g., `"os"` for `"os.path"`) |
| `search_log` | `list[PathSearchEntry]` | sys.path entries that were checked |
| `shadows` | `list[ShadowWarning]` | Detected import shadows |
| `error` | <code>str &#124; None</code> | Why the lookup failed, when it was more than "not found" (invalid name, or the parent package raised) |
| `provided_by` | `list[ProvidingPackage]` | Installed distributions the module belongs to (empty for stdlib and local modules) |

`resolved_path` and `module_type` describe what a fresh interpreter would import; modules already imported by the calling process do not decide them. A dotted name is resolved through its parent package, normally by importing it as Python does. When the calling process holds another copy of the parent than a fresh program would import, the fresh copy is followed on disk and nothing is imported.

### Methods

#### `to_dict() -> dict`

Returns a JSON-serializable dictionary of the full trace.

---

## `PathSearchEntry`

Frozen dataclass for one entry in the sys.path search log.

| Field | Type | Description |
|-------|------|-------------|
| `path` | `str` | The sys.path entry that was checked |
| `result` | `SearchResult` | `FOUND`, `NOT_FOUND`, or `SKIPPED` |
| `candidate` | <code>str &#124; None</code> | File path found (if result is `FOUND`) |
| `index` | `int` | Position of the entry in `sys.path` |

---

## `ShadowWarning`

Frozen dataclass for a detected import shadow.

| Field | Type | Description |
|-------|------|-------------|
| `shadow_path` | `str` | Path of the file causing the shadow |
| `shadowed_module` | `str` | Name of the module being shadowed |
| `description` | `str` | Human-readable description of the shadow |

---

## `ProvidingPackage`

Frozen dataclass for the installed distribution a traced module belongs to: the one whose file list (`RECORD`) names the resolved file. A namespace package lists every distribution that installs into it.

| Field | Type | Description |
|-------|------|-------------|
| `name` | `str` | Install name (e.g., `"PyYAML"` for the module `yaml`) |
| `version` | `str` | Installed version |
| `installer` | <code>str &#124; None</code> | Tool that installed it (`"pip"`, `"uv"`, `"conda"`, ...) if recorded |
| `required_by` | `list[str]` | Installed packages that require it |

`required_by` reads the requirements other packages declare. Environment markers are not evaluated; only requirements that belong to an optional extra are left out.

---

## `scan_path`

```python
from pywho import scan_path
from pathlib import Path

results = scan_path(Path("."), check_installed=True)
```

**Parameters:**

| Name | Type | Default | Description |
|------|------|---------|-------------|
| `root` | `Path` | *(required)* | Directory or file to scan |
| `check_installed` | `bool` | `True` | Also check against installed packages (not just stdlib) |
| `exclude_dirs` | <code>frozenset[str] &#124; None</code> | `None` | Directory names to skip. Replaces the default list. |
| `ignore_names` | <code>frozenset[str] &#124; None</code> | `None` | Module names to ignore. Replaces the default list. |

**Returns:** `list[ShadowResult]`, stdlib shadows first.

---

## `ShadowResult`

Frozen dataclass for a detected shadow file.

| Field | Type | Description |
|-------|------|-------------|
| `path` | `Path` | Path to the shadowing file |
| `module_name` | `str` | Name of the module being shadowed |
| `shadows` | `str` | What it shadows: `"stdlib"` or `"installed:<pkg>"` |
| `severity` | `Severity` | `HIGH` (stdlib) or `MEDIUM` (installed) |
| `description` | `str` | Human-readable description |

### Methods

#### `to_dict() -> dict`

Returns the JSON-serializable dictionary that `pywho scan --json` prints.

---

## `Severity`

Enum for shadow severity levels.

| Value | Description |
|-------|-------------|
| `Severity.HIGH` | Shadows a stdlib module |
| `Severity.MEDIUM` | Shadows an installed package |

---

## `run_doctor`

```python
from pywho import run_doctor

results = run_doctor()
```

Runs every health check against the current interpreter and shell. To compare `python` and `pip` on PATH it starts each of them once.

**Returns:** `list[CheckResult]`, in a fixed order. A check that cannot run is reported as a warning; `run_doctor` does not raise for it.

---

## `CheckResult`

Frozen dataclass for what one health check found.

| Field | Type | Description |
|-------|------|-------------|
| `name` | `str` | Stable id of the check: `"venv"`, `"commands"`, `"env-vars"`, `"sys-path"`, `"packages"`, `"pth-files"`, `"externally-managed"` |
| `status` | `Status` | `OK`, `INFO`, `WARN` or `FAIL` |
| `summary` | `str` | One-line result |
| `details` | `list[str]` | The paths, values or hints behind the result |

One check can return more than one result (for example `packages` reports duplicates and broken folders separately).

### Methods

#### `to_dict() -> dict`

Returns the JSON-serializable dictionary that `pywho doctor --json` prints.

---

## `Status`

Enum for the outcome of a health check (`pywho.doctor.Status`).

| Value | Description |
|-------|-------------|
| `Status.OK` | Nothing found |
| `Status.INFO` | Worth knowing, nothing to fix |
| `Status.WARN` | A likely cause of confusion |
| `Status.FAIL` | The wrong environment is in use |

---

## `diff_reports`

```python
from pywho import diff_reports, inspect_environment
from pywho.differ import load_snapshot

mine = inspect_environment().to_dict()
theirs = load_snapshot("theirs.json")
diff = diff_reports(mine, theirs)
```

**Parameters:**

| Name | Type | Description |
|------|------|-------------|
| `a` | `dict` | First report: `EnvironmentReport.to_dict()` or a loaded snapshot |
| `b` | `dict` | Second report |

**Returns:** `EnvDiff`

**Raises:** `ValueError` if an argument is not a pywho report.

Folder paths are not compared. Packages are compared only when both reports were made with their package list (`packages_listed`; for snapshots from before 0.4.0: a non-empty `packages` list).

---

## `load_snapshot`

```python
from pywho.differ import load_snapshot

report = load_snapshot("env.json")
```

Reads a file written by `pywho --json`. UTF-8 and UTF-16 files are both accepted.

**Raises:** `OSError` if the file cannot be read, `ValueError` if it is not a pywho snapshot.

---

## `EnvDiff`

Frozen dataclass for everything that differs between two reports.

| Field | Type | Description |
|-------|------|-------------|
| `fields` | `list[FieldChange]` | Environment fields with different values |
| `packages` | `list[PackageChange]` | Packages missing on one side or with different versions |
| `packages_compared` | `bool` | `False` when a report has no package list |
| `has_differences` | `bool` | Property: whether anything differs |

### Methods

#### `to_dict() -> dict`

Returns the JSON-serializable dictionary that `pywho diff --json` prints.

---

## `FieldChange`

| Field | Type | Description |
|-------|------|-------------|
| `name` | `str` | Dotted name of the field (e.g., `"interpreter.version"`) |
| `a` | `object` | Value in the first report |
| `b` | `object` | Value in the second report |

---

## `PackageChange`

| Field | Type | Description |
|-------|------|-------------|
| `name` | `str` | Package name |
| `a` | <code>str &#124; None</code> | Version in the first report; `None` if not installed there |
| `b` | <code>str &#124; None</code> | Version in the second report; `None` if not installed there |
