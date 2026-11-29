# Installation

## Requirements

- Python 3.10 or later
- No additional dependencies (stdlib only)

## With pip

```bash
pip install pywho
```

## With uv

```bash
uv add --dev pywho
```

## Run as module

After installing, pywho can also be run as a module:

```bash
python -m pywho
```

## Use one install for every project

`uvx pywho`, `pipx run pywho` and `uv run --with pywho pywho` all run pywho inside a separate, temporary environment. On their own they describe that environment, not your project. With `uvx` or `pipx run`, point pywho at the project with `--python`:

```bash
uvx pywho --python .venv
pipx run pywho --python .venv doctor
```

`--python` takes an interpreter, a command on PATH, or a virtual environment folder. pywho does not need to be installed in the target, which must be Python 3.10 or newer.

## From source

```bash
git clone https://github.com/AhsanSheraz/pywho.git
cd pywho
pip install .
```

## Development install

```bash
git clone https://github.com/AhsanSheraz/pywho.git
cd pywho
uv venv && source .venv/bin/activate
uv pip install -e ".[dev]"
```

## Verify installation

```bash
pywho --version
```
