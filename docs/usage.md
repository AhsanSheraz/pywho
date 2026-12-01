# Usage

## CLI

### Basic inspection

```bash
pywho
```

Prints a formatted report of your current Python environment.

### JSON output

```bash
pywho --json
```

Outputs a JSON object — useful for CI pipelines, scripting, or sharing in bug reports.

### Include installed packages

```bash
pywho --packages
```

Adds a full list of installed packages with versions to the output.

### Skip pip version check

```bash
pywho --no-pip
```

Leaves the pip version out of the report. The version is read from pip's installed metadata, so the check is cheap either way.

### Run as a module

```bash
python -m pywho
```

Python puts the current folder first on `sys.path` for `-m`. pywho takes that entry off before it loads its own imports, so a project file named `json.py` or `enum.py` is reported, not imported by pywho itself. The `sys.path` in the report therefore does not start with the current folder; `pywho trace` still searches it first.

### Combine flags

```bash
pywho --json --packages
```

## Import tracing

### Trace where an import resolves

```bash
pywho trace requests
```

Shows:

- The resolved file path — the file a fresh program started in this folder would import
- Module type (stdlib, third-party, local, builtin, frozen)
- The installed package the module belongs to, the tool that installed it, and the packages that require it
- The sys.path search order, numbered by the real position of each entry in `sys.path`
- Shadow warnings (if a local file shadows a real module)

The current folder is searched first, as it is when you run a script from it. That is how a `requests.py` next to your code is found.

### Dotted names

```bash
pywho trace requests.adapters
```

A top-level name is looked up without importing it. A dotted name imports its parent package first (`requests` here), exactly as Python would. If that import raises, the trace shows the error under `Reason:` instead of crashing.

One case imports nothing: when a file in your project hides a module that pywho itself uses (a local `json.py`), the local file is followed on disk. You then see what a fresh program would get, for example `No module named 'json.decoder'; 'json' is not a package`.

### Full search log

```bash
pywho trace json --verbose
```

Shows every sys.path entry that was checked, not just the abbreviated version.

### JSON trace output

```bash
pywho trace requests --json
```

### Shadow detection

If a local file shadows a stdlib or installed package, you'll see:

```
WARNING: '/home/dev/project/requests.py' shadows installed package at '/home/dev/project/.venv/lib/python3.12/site-packages/requests/__init__.py'
```

## Shadow scanning

### Scan a project for shadows

```bash
pywho scan .
```

Recursively scans for `.py` files that shadow stdlib or installed packages.

"Installed" means importable from a `site-packages` folder. A project file never counts as shadowing itself, so `pywho scan .`, `python -m pywho scan .` and a project installed in editable mode all give the same result.

### Scan stdlib only (faster)

```bash
pywho scan . --no-installed
```

### Scan with JSON output

```bash
pywho scan . --json
```

### Scan a specific directory

```bash
pywho scan src/
```

### Scan a single file

```bash
pywho scan math.py
```

Smart exclusions — these directories are automatically skipped:

- `.venv`, `venv`, `env`, `.env`
- `__pycache__`, `.git`, `.tox`, `.mypy_cache`
- `node_modules`, `dist`, `build`, `.eggs`

Common non-module files are ignored: `setup.py`, `conftest.py`, `manage.py`, `__main__.py`. So are files whose name cannot be imported, such as `my-script.py`. A package folder is checked by its folder name: `json/__init__.py` shadows `json`.

### Scan in Python code

```python
from pywho import scan_path
from pathlib import Path

results = scan_path(Path("."))
for r in results:
    print(f"[{r.severity.value.upper()}] {r.path} shadows {r.module_name}")
```

## Health checks

### Check the environment

```bash
pywho doctor
```

Runs these checks and prints one line per result:

| Check | Result when it finds something |
|-------|--------------------------------|
| Activated environment (`VIRTUAL_ENV`) is the Python that is running | `FAIL` |
| `python` and `pip` on PATH belong to the same environment | `FAIL` |
| `PYTHONPATH` / `PYTHONHOME` are set | `WARN` |
| Every `sys.path` entry exists | `WARN` |
| A package is installed in two versions, or a package folder has no metadata | `WARN` |
| A `.pth` file points to a folder that does not exist | `WARN` |
| A `.pth` file runs code at startup (normal for some tools) | `INFO` |
| The Python is externally managed (PEP 668) and refuses `pip install` | `INFO` |

To compare `python` and `pip`, doctor starts each of them once. Nothing else is executed.

### JSON output

```bash
pywho doctor --json
```

Each entry has `name`, `status` (`ok`, `info`, `warn`, `fail`), `summary` and `details`.

## Comparing environments

### Save a snapshot

```bash
pywho --json --packages > env.json
```

### Compare two snapshots

```bash
pywho diff mine.json theirs.json
```

Shows the environment fields that differ (Python version, implementation, platform, virtual environment type, package manager, pip version) and the packages that are missing on one side or have a different version.

Folder paths are not compared: they differ on every machine. A snapshot made without `--packages` has no package list, so packages are then left out and the output says so.

Snapshots written by Windows PowerShell's `>` (UTF-16) are read as they are.

### JSON output

```bash
pywho diff mine.json theirs.json --json
```

## Inspecting another interpreter

Every command accepts `--python`, before or after the subcommand:

```bash
pywho --python .venv
pywho --python /usr/bin/python3.11 --packages
pywho --python python3 doctor
pywho trace requests --python ../other-project/.venv
```

The value can be an interpreter, a command on PATH, or a virtual environment folder. pywho runs the command inside that interpreter and does not need to be installed there, so one global install can inspect every project:

```bash
uvx pywho --python .venv
```

The target must be Python 3.10 or newer. pywho's own environment never appears in the report.

How a name without a path separator is read:

- A virtual environment folder of that name in the current folder is used (`env`, `.venv`).
- Otherwise it is a command on PATH. A program file in the current folder is never started this way: write `./python.exe` to run one.
- A name that reads as an interpreter command (it starts with `py`, such as `python3`) and is both a folder here and a command on PATH is refused. Write `./python3` for the folder or give the full path of the command.

## Exit codes

| Code | Meaning |
|------|---------|
| `0`  | Success: no shadows (`trace`, `scan`), no failed check (`doctor`), no differences (`diff`) |
| `1`  | Shadows detected (`trace`, `scan`), a check failed (`doctor`), or the snapshots differ (`diff`) |
| `2`  | Error: a path does not exist, a snapshot cannot be read, or the `--python` interpreter was not found, could not be started, or is older than Python 3.10 |

## Python library

```python
from pywho import inspect_environment

report = inspect_environment()

# Access fields directly
print(report.executable)
print(report.version)
print(report.venv.is_active)
print(report.venv.type)
print(report.package_manager)

# Skip package listing for speed
report = inspect_environment(include_packages=False)

# Serialize to dict (JSON-compatible)
data = report.to_dict()
```

## Common workflows

### Paste into a GitHub issue

```bash
pywho --json | pbcopy  # macOS
pywho --json | xclip   # Linux
pywho --json | clip    # Windows
```

Piped or redirected output is always plain text, without color codes.

### Save environment snapshot in CI

```bash
pywho --json --packages > environment.json
```

### Compare two environments

```bash
# On machine A
pywho --json --packages > env-a.json

# On machine B
pywho --json --packages > env-b.json

# Diff
pywho diff env-a.json env-b.json
```

### Fail a CI job on a broken environment

```bash
pywho doctor
```

### Debug a mysterious ImportError

```bash
pywho trace requests
# Shows exactly which file Python is loading and if it's shadowed
```

### Find the package behind an import name

```bash
pywho trace yaml
# Package: PyYAML 6.0.2 (installed by pip)
```

### Trace imports in Python code

```python
from pywho import trace_import

trace = trace_import("requests")
print(trace.resolved_path)
print(trace.module_type)

if trace.shadows:
    for s in trace.shadows:
        print(f"WARNING: {s.description}")
```
