"""pywho - One command to explain your Python environment."""

import os
import sys

# `python -m pywho` starts with the current folder first on sys.path. pywho would then
# import a project file named json.py or enum.py in place of the real module, which is the
# very problem it is asked to report. For that way of starting only, the entry is taken
# off before pywho imports anything else (`pywho trace` still searches the folder first).
# While Python is still locating the -m module, sys.argv[0] is "-m"; sys.orig_argv names it.
if sys.argv[:1] == ["-m"] and sys.path and "-m" in sys.orig_argv[:-1]:  # pragma: no cover
    # (Runs only in a `python -m pywho` process; tests/test_main_module.py starts those.)
    _target = sys.orig_argv[sys.orig_argv.index("-m") + 1]
    if _target.partition(".")[0] == __name__:
        try:
            _is_cwd = not sys.path[0] or os.path.samefile(sys.path[0], os.getcwd())
        except OSError:
            _is_cwd = False
        if _is_cwd:
            del sys.path[0]

from pywho.differ import EnvDiff, diff_reports
from pywho.doctor import CheckResult, run_doctor
from pywho.inspector import EnvironmentReport, inspect_environment
from pywho.scanner import ShadowResult, scan_path
from pywho.tracer import TraceReport, trace_import

__version__ = "0.4.0"
__all__ = [
    "CheckResult",
    "EnvDiff",
    "EnvironmentReport",
    "ShadowResult",
    "TraceReport",
    "__version__",
    "diff_reports",
    "inspect_environment",
    "run_doctor",
    "scan_path",
    "trace_import",
]
