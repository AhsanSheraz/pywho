# Security Policy

## Supported Versions

| Version | Supported          |
|---------|--------------------|
| 0.4.x   | :white_check_mark: |
| < 0.4   | :x:                |

## Reporting a Vulnerability

If you discover a security vulnerability, please report it responsibly:

1. **Do not** open a public GitHub issue.
2. Email [ahsansheraz@gmail.com](mailto:ahsansheraz@gmail.com) with details.
3. Include steps to reproduce, if possible.

You can expect an initial response within 48 hours. Once confirmed, a fix will be released as a patch version as soon as possible.

## Scope

pywho is a read-only diagnostic tool that:
- Does **not** modify the filesystem
- Does **not** make network requests
- Uses only Python stdlib modules (zero dependencies)

pywho starts other code in exactly three cases, each of which you ask for:
- `pywho trace pkg.sub` imports the parent package `pkg`, as Python itself would, so that package's import-time code runs. No `.pyc` files are written for it. Tracing a top-level name does not import that module; import hooks the environment has already installed (setuptools, editable installs) are still asked, as they are for any import. While a trace runs, the current folder is first on the search path, as it is for a program started there, so a module such a hook imports at that moment can come from that folder.
- `pywho doctor` runs the `python` and `pip` commands found on your `PATH` once each, to compare them.
- `--python PATH` runs the interpreter you name.

Commands are looked up in the `PATH` folders only. A `python.bat` or `pip.exe` that sits in the current folder is never started, on Windows either. When a `--python` name that reads as an interpreter command (it starts with `py`, such as `python3`) is both a folder in the current folder and a command on `PATH`, pywho stops and asks which one you mean.

Only use these on code and interpreters you would be willing to run yourself.

Text that pywho did not write (file and folder names, snapshot files, package metadata) is printed with control characters escaped, so it cannot move the cursor or rewrite parts of a report.

The remaining risk surface is information disclosure: environment details, paths and environment variable values (`PYTHONPATH`, `PYTHONHOME`) are shown in the output. Review the output before you paste it somewhere public.
