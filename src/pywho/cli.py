"""Command-line interface for pywho."""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from pywho import __version__
from pywho._paths import which
from pywho.diff_formatter import format_diff
from pywho.differ import diff_reports, load_snapshot
from pywho.doctor import Status, run_doctor, shell_path
from pywho.doctor_formatter import format_doctor
from pywho.formatter import format_report
from pywho.inspector import inspect_environment
from pywho.scan_formatter import format_scan
from pywho.scanner import scan_path
from pywho.trace_formatter import format_trace
from pywho.tracer import trace_import

if TYPE_CHECKING:
    from collections.abc import Sequence


def _add_shared_flags(parser: argparse.ArgumentParser, *, subcommand: bool) -> None:
    """Add the flags that work both before and after a subcommand."""
    # A subcommand parser must not reset a flag that was given before the subcommand,
    # so its own defaults are suppressed.
    parser.add_argument(
        "--json",
        action="store_true",
        dest="json_output",
        default=argparse.SUPPRESS if subcommand else False,
        help="Output as JSON (for scripting, CI, or sharing).",
    )
    parser.add_argument(
        "--python",
        metavar="PATH",
        default=argparse.SUPPRESS if subcommand else None,
        help=(
            "Run inside another interpreter: a python executable, a command name, "
            "or a virtual environment folder. pywho need not be installed there."
        ),
    )


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pywho",
        description="Explain your Python environment in one command.",
    )
    subparsers = parser.add_subparsers(dest="command")

    # --- trace subcommand ---
    trace_parser = subparsers.add_parser(
        "trace",
        help="Trace where an import resolves and why.",
    )
    trace_parser.add_argument(
        "module",
        help=(
            "Module name to trace (e.g., requests, json, os.path). "
            "A dotted name imports its parent package."
        ),
    )
    trace_parser.add_argument(
        "--verbose",
        action="store_true",
        help="Show all sys.path entries, including skipped ones.",
    )
    _add_shared_flags(trace_parser, subcommand=True)

    # --- scan subcommand ---
    scan_parser = subparsers.add_parser(
        "scan",
        help="Scan a project for files that shadow stdlib or installed packages.",
    )
    scan_parser.add_argument(
        "path",
        nargs="?",
        default=".",
        help="Directory or file to scan (default: current directory).",
    )
    scan_parser.add_argument(
        "--no-installed",
        action="store_true",
        help="Only check against stdlib, skip installed package checks.",
    )
    _add_shared_flags(scan_parser, subcommand=True)

    # --- doctor subcommand ---
    doctor_parser = subparsers.add_parser(
        "doctor",
        help="Check the environment for the usual causes of import and install problems.",
    )
    _add_shared_flags(doctor_parser, subcommand=True)

    # --- diff subcommand ---
    diff_parser = subparsers.add_parser(
        "diff",
        help="Compare two snapshots made with `pywho --json --packages`.",
    )
    diff_parser.add_argument("snapshot_a", metavar="A", help="First snapshot file.")
    diff_parser.add_argument("snapshot_b", metavar="B", help="Second snapshot file.")
    _add_shared_flags(diff_parser, subcommand=True)

    # --- top-level flags (for default env report) ---
    _add_shared_flags(parser, subcommand=False)
    parser.add_argument(
        "--packages",
        "-p",
        action="store_true",
        help="Include list of all installed packages.",
    )
    parser.add_argument(
        "--no-pip",
        action="store_true",
        help="Skip pip version detection.",
    )
    parser.add_argument(
        "--version",
        "-v",
        action="version",
        version=f"pywho {__version__}",
    )
    return parser


def _run_trace(args: argparse.Namespace) -> int:
    """Handle the 'trace' subcommand."""
    # The installed command starts with its own folder first on sys.path. A program run
    # from here would have this folder first instead, so trace as if started here.
    try:
        cwd: str | None = os.getcwd()
    except OSError:  # the folder was deleted while the shell still stands in it
        cwd = None
    # Tracing "pkg.sub" imports pkg. That must not leave __pycache__ folders in the
    # user's project, and whatever pkg prints must not land in front of the report.
    sys.dont_write_bytecode = True
    with contextlib.redirect_stdout(sys.stderr):
        report = trace_import(args.module, verbose=args.verbose, from_folder=cwd)

    if args.json_output:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(format_trace(report))

    # Exit 1 if shadows detected, 0 otherwise
    return 1 if report.shadows else 0


def _run_scan(args: argparse.Namespace) -> int:
    """Handle the 'scan' subcommand."""
    try:
        target = Path(args.path).resolve()
        usable = target.exists()
    except (OSError, RuntimeError):  # deleted current folder, or a link that loops
        usable = False
    if not usable:
        print(f"Error: path '{args.path}' does not exist.", file=sys.stderr)
        return 2

    try:
        results = scan_path(target, check_installed=not args.no_installed)
    except RecursionError:
        print(f"Error: the folders under '{args.path}' are nested too deep.", file=sys.stderr)
        return 2

    if args.json_output:
        print(json.dumps([r.to_dict() for r in results], indent=2))
    else:
        root = target if target.is_dir() else target.parent
        print(format_scan(results, root))

    return 1 if results else 0


def _run_doctor(args: argparse.Namespace) -> int:
    """Handle the 'doctor' subcommand."""
    results = run_doctor()

    if args.json_output:
        print(json.dumps([r.to_dict() for r in results], indent=2))
    else:
        print(format_doctor(results))

    # Exit 1 only for a real problem; warnings are advice.
    return 1 if any(r.status is Status.FAIL for r in results) else 0


def _run_diff(args: argparse.Namespace) -> int:
    """Handle the 'diff' subcommand."""
    reports = []
    for path in (args.snapshot_a, args.snapshot_b):
        try:
            reports.append(load_snapshot(path))
        except (OSError, ValueError, RecursionError) as exc:  # RecursionError: absurd nesting
            reason = (exc.strerror or exc) if isinstance(exc, OSError) else exc
            print(f"Error: cannot use snapshot '{path}': {reason}", file=sys.stderr)
            return 2

    diff = diff_reports(reports[0], reports[1])

    if args.json_output:
        print(json.dumps(diff.to_dict(), indent=2))
    else:
        print(format_diff(diff, args.snapshot_a, args.snapshot_b))

    # Same convention as the `diff` tool: 1 when the snapshots differ
    return 1 if diff.has_differences else 0


def _run_inspect(args: argparse.Namespace) -> int:
    """Handle the default environment inspection."""
    report = inspect_environment(include_packages=args.packages, include_pip=not args.no_pip)

    if args.json_output:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(format_report(report, show_packages=args.packages))

    return 0


def _dispatch(args: argparse.Namespace) -> int:
    """Run the command the arguments ask for, in this interpreter."""
    # Redirected output on Windows uses the ANSI code page. A path it cannot encode must
    # be shown escaped, not end a diagnostic tool with UnicodeEncodeError.
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if reconfigure is not None:
        reconfigure(errors="backslashreplace")

    handlers = {
        "trace": _run_trace,
        "scan": _run_scan,
        "doctor": _run_doctor,
        "diff": _run_diff,
    }
    return handlers.get(args.command, _run_inspect)(args)


def _find_python(value: str) -> str:
    """Resolve --python: an interpreter path, a command name, or an environment folder.

    Raises LookupError, with a message for the user, when there is no clear answer.
    """
    # venv layout first, then a conda environment on Windows (python.exe at the top)
    layouts = (
        [("Scripts", "python.exe"), ("python.exe",)] if os.name == "nt" else [("bin", "python")]
    )
    candidates = (os.path.join(value, *layout) for layout in layouts)
    in_folder = next((c for c in candidates if os.path.isfile(c)), None)

    if os.path.dirname(value):  # written as a path: only that place counts
        endings = ["", *os.environ.get("PATHEXT", "").split(";")] if os.name == "nt" else [""]
        as_file = next((value + e for e in endings if os.path.isfile(value + e)), None)
        found = in_folder or as_file
    else:
        on_path = which(value)
        # Only a name that reads as an interpreter (python3, pypy3, py) is in doubt. For
        # `env` or `test` the command on PATH is no Python: the user means the folder.
        if in_folder and on_path and value.lower().startswith("py"):
            # The folder may have been put there by the project, and the command may not
            # be what the user meant. Starting either on a guess would be wrong.
            folder = os.path.join(os.curdir, value)
            raise LookupError(
                f"'{value}' is both a folder here and a command on PATH. "
                f"Write '{folder}' for the folder, or the full path of the command."
            )
        found = in_folder or on_path
    if found is None:
        raise LookupError(f"no Python interpreter found at '{value}'.")
    # A full path: Windows can refuse to start a relative one written with "/" (when
    # NoDefaultCurrentDirectoryInExePath is set). abspath follows no links, so a virtual
    # environment's python stays that environment's python.
    return os.path.abspath(found)


def _run_in_python(python: str, args: argparse.Namespace) -> int:
    """Run the command inside another interpreter and return its exit code."""
    import subprocess

    forwarded = {key: value for key, value in vars(args).items() if key != "python"}
    # The arguments travel in the environment: a command line would be mangled by the
    # .bat shims some tools (pyenv-win) put in front of python.
    env = {**os.environ, "PYWHO_FORWARDED_ARGS": json.dumps(forwarded)}
    # The target must see the user's PATH, not the one uvx prepared for pywho itself.
    path = shell_path()
    if path is not None:
        env["PATH"] = path
    bootstrap = str(Path(__file__).with_name("_bootstrap.py"))
    try:
        return subprocess.call([python, bootstrap], env=env)
    except OSError as exc:
        print(f"Error: cannot run '{python}': {exc.strerror or exc}", file=sys.stderr)
        return 2


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for the CLI."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.python is not None:
        try:
            python = _find_python(args.python)
        except LookupError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            return 2
        return _run_in_python(python, args)

    return _dispatch(args)


if __name__ == "__main__":
    raise SystemExit(main())
