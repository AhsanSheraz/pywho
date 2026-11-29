"""Entry point that the target interpreter runs for ``pywho --python``.

This file is run as a script by another Python, so it must parse on every Python, very
old ones included: no f-strings and no annotations here. It loads this copy of pywho
straight from its folder without adding anything to sys.path. The report then describes
the target environment, never the environment pywho is installed in.
"""

import os
import sys

if __name__ == "__main__":  # pragma: no cover - runs only inside the other interpreter
    if sys.version_info < (3, 10):
        sys.stderr.write(
            "Error: pywho needs Python 3.10 or newer; this interpreter is %d.%d.\n"
            % sys.version_info[:2]
        )
        sys.exit(2)

    import argparse
    import importlib.util
    import json

    package_dir = os.path.dirname(os.path.realpath(__file__))

    # Running a script puts its folder first on sys.path. Here that folder is pywho
    # itself; remove it so pywho's files can never shadow the target's own modules.
    if sys.path and os.path.realpath(sys.path[0]) == package_dir:
        del sys.path[0]
    sys.dont_write_bytecode = True  # leave no .pyc files of another Python version behind

    spec = importlib.util.spec_from_file_location(
        "pywho",
        os.path.join(package_dir, "__init__.py"),
        submodule_search_locations=[package_dir],
    )
    if spec is None or spec.loader is None:
        raise ImportError("cannot load pywho from " + package_dir)
    module = importlib.util.module_from_spec(spec)
    sys.modules["pywho"] = module
    spec.loader.exec_module(module)

    from pywho.cli import _dispatch

    forwarded = json.loads(os.environ.pop("PYWHO_FORWARDED_ARGS"))
    sys.exit(_dispatch(argparse.Namespace(**forwarded)))
