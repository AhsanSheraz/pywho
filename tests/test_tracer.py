"""Tests for the import resolution tracer."""

from __future__ import annotations

import json
import os
import sys
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest

from pywho.tracer import (
    ModuleType,
    PathSearchEntry,
    ProvidingPackage,
    SearchResult,
    _candidate_in,
    _classify_module,
    _detect_shadows,
    _find_candidates_on_path,
    _resolved_path,
    trace_import,
)
from tests.helpers import fake_dist

if TYPE_CHECKING:
    from pathlib import Path

_STDLIB_DIR = os.path.dirname(os.__file__)


def _spec(origin: str | None) -> SimpleNamespace:
    """A stand-in for the one ModuleSpec field _classify_module reads."""
    return SimpleNamespace(origin=origin)


class TestTraceStdlib:
    """Test tracing stdlib modules."""

    def test_trace_os_resolves_to_the_stdlib_file(self) -> None:
        report = trace_import("os")
        assert report.module_name == "os"
        assert report.module_type == ModuleType.STDLIB
        assert report.resolved_path is not None
        assert os.path.samefile(report.resolved_path, os.__file__)

    def test_trace_os_path_resolves_to_the_real_module(self) -> None:
        report = trace_import("os.path")
        assert report.submodule_of == "os"
        assert report.module_type == ModuleType.STDLIB
        assert report.resolved_path is not None
        assert os.path.samefile(report.resolved_path, os.path.__file__)

    def test_trace_json(self) -> None:
        report = trace_import("json")
        assert report.module_type == ModuleType.STDLIB
        assert report.resolved_path is not None
        assert os.path.samefile(report.resolved_path, json.__file__)
        assert report.is_package is True

    def test_trace_sys(self) -> None:
        report = trace_import("sys")
        assert report.module_name == "sys"
        assert report.module_type == ModuleType.BUILTIN

    def test_trace_math(self) -> None:
        report = trace_import("math")
        assert report.module_name == "math"
        assert report.resolved_path is not None


class TestTraceThirdParty:
    """Test tracing installed third-party packages."""

    def test_trace_pytest(self) -> None:
        report = trace_import("pytest")
        assert report.module_name == "pytest"
        assert report.resolved_path is not None
        assert report.module_type == ModuleType.THIRD_PARTY
        assert report.is_package is True

    def test_trace_not_installed(self) -> None:
        report = trace_import("nonexistent_module_xyz_12345")
        assert report.module_type == ModuleType.NOT_FOUND
        assert report.resolved_path is None
        assert report.error is None

    def test_namespace_package_resolves_to_its_folder(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # A package folder without __init__.py, like `google` or `azure`.
        (tmp_path / "nspkg_xyz").mkdir()
        (tmp_path / "nspkg_xyz" / "mod.py").write_text("")
        monkeypatch.syspath_prepend(str(tmp_path))
        report = trace_import("nspkg_xyz")
        assert report.is_package is True
        assert report.module_type == ModuleType.LOCAL
        assert report.resolved_path is not None
        assert os.path.samefile(report.resolved_path, tmp_path / "nspkg_xyz")


class TestTraceShadows:
    """Test shadow detection."""

    def test_local_file_hiding_a_stdlib_module_is_reported(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        shadow = tmp_path / "colorsys.py"
        shadow.write_text("# shadow")
        monkeypatch.syspath_prepend(str(tmp_path))
        monkeypatch.delitem(sys.modules, "colorsys", raising=False)

        report = trace_import("colorsys")

        assert report.resolved_path is not None
        assert os.path.samefile(report.resolved_path, shadow)
        assert report.module_type == ModuleType.LOCAL
        assert [s.shadowed_module for s in report.shadows] == ["colorsys"]
        assert "shadows stdlib module 'colorsys'" in report.shadows[0].description

    def test_resolution_ignores_modules_this_process_already_imported(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # pywho itself imports json; a fresh program in this folder would get the local file.
        shadow = tmp_path / "json.py"
        shadow.write_text("# shadow")
        monkeypatch.syspath_prepend(str(tmp_path))
        assert "json" in sys.modules

        report = trace_import("json")

        assert report.resolved_path is not None
        assert os.path.samefile(report.resolved_path, shadow)
        assert report.module_type == ModuleType.LOCAL
        assert [s.shadowed_module for s in report.shadows] == ["json"]

    def test_no_shadow_for_clean_module(self) -> None:
        assert trace_import("json").shadows == []

    def test_from_folder_later_on_sys_path_is_still_searched_first(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # An editable install can list the project folder at the END of sys.path, yet a
        # program started in the folder still has it first.
        shadow = tmp_path / "colorsys.py"
        shadow.write_text("# shadow")
        monkeypatch.delitem(sys.modules, "colorsys", raising=False)
        monkeypatch.setattr(sys, "path", [*sys.path, str(tmp_path)])

        report = trace_import("colorsys", from_folder=str(tmp_path))

        assert report.resolved_path is not None
        assert os.path.samefile(report.resolved_path, shadow)
        assert [s.shadowed_module for s in report.shadows] == ["colorsys"]

    def test_from_folder_takes_the_place_of_the_launcher_entry(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # The installed command has its own script folder as sys.path[0]. A program
        # started in from_folder has from_folder there instead, so files next to the
        # launcher must not be found.
        launcher_dir = tmp_path / "bin"
        launcher_dir.mkdir()
        (launcher_dir / "colorsys.py").write_text("# next to the launcher")
        project = tmp_path / "project"
        project.mkdir()
        monkeypatch.setattr(sys, "argv", [str(launcher_dir / "pywho")])
        monkeypatch.setattr(sys, "path", [str(launcher_dir), *sys.path])
        monkeypatch.delitem(sys.modules, "colorsys", raising=False)
        path_before = sys.path.copy()

        report = trace_import("colorsys", from_folder=str(project), verbose=True)

        assert report.module_type == ModuleType.STDLIB
        assert report.shadows == []
        assert (report.search_log[0].index, report.search_log[0].path) == (0, str(project))
        assert str(launcher_dir) not in [e.path for e in report.search_log]
        assert sys.path == path_before

    def test_from_folder_takes_the_place_of_a_windows_launcher(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # On Windows the installed command is pywho.exe, a zip that Python runs: sys.path[0]
        # is that file, while sys.argv[0] is the same path without ".exe".
        launcher = tmp_path / "Scripts" / "pywho.exe"
        launcher.parent.mkdir()
        launcher.write_bytes(b"")
        project = tmp_path / "project"
        project.mkdir()
        monkeypatch.setattr(sys, "argv", [str(tmp_path / "Scripts" / "pywho")])
        monkeypatch.setattr(sys, "path", [str(launcher), *sys.path])
        path_before = sys.path.copy()

        report = trace_import("json", from_folder=str(project), verbose=True)

        assert (report.search_log[0].index, report.search_log[0].path) == (0, str(project))
        assert str(launcher) not in [e.path for e in report.search_log]
        assert sys.path == path_before

    @pytest.mark.parametrize("name", ["encodings", "io", "os", "abc", "site", "stat", "codecs"])
    def test_module_loaded_at_startup_cannot_be_shadowed_from_the_program_folder(
        self, tmp_path: Path, name: str
    ) -> None:
        # Python imports these while it starts, before the program's folder is on sys.path.
        (tmp_path / f"{name}.py").write_text("")

        report = trace_import(name, from_folder=str(tmp_path))

        assert report.module_type == ModuleType.STDLIB
        assert report.shadows == []

    def test_dotted_name_of_a_module_that_cannot_be_shadowed(self, tmp_path: Path) -> None:
        (tmp_path / "os.py").write_text("")

        report = trace_import("os.path", from_folder=str(tmp_path))

        assert report.module_type == ModuleType.STDLIB
        assert report.shadows == []

    def test_dotted_name_under_a_file_that_hides_a_loaded_package(self, tmp_path: Path) -> None:
        # This process has the real json loaded. A fresh program in the folder would get
        # the local json.py, which is not a package, and fail on `import json.decoder`.
        (tmp_path / "json.py").write_text("x = 1")

        report = trace_import("json.decoder", from_folder=str(tmp_path))

        assert report.module_type == ModuleType.NOT_FOUND
        assert report.resolved_path is None
        assert report.error is not None
        assert "'json' is not a package" in report.error
        assert [s.shadowed_module for s in report.shadows] == ["json"]

    def test_dotted_name_resolves_inside_the_package_that_hides_a_loaded_one(
        self, tmp_path: Path
    ) -> None:
        local = tmp_path / "json"
        local.mkdir()
        (local / "__init__.py").write_text("")
        (local / "decoder.py").write_text("")

        report = trace_import("json.decoder", from_folder=str(tmp_path))

        assert report.resolved_path is not None
        assert os.path.samefile(report.resolved_path, local / "decoder.py")
        assert report.module_type == ModuleType.LOCAL
        assert report.submodule_of == "json"

    def test_dotted_name_missing_from_the_package_that_hides_a_loaded_one(
        self, tmp_path: Path
    ) -> None:
        local = tmp_path / "json"
        local.mkdir()
        (local / "__init__.py").write_text("")

        report = trace_import("json.decoder", from_folder=str(tmp_path))

        assert report.module_type == ModuleType.NOT_FOUND
        assert report.error is None

    def test_from_folder_is_searched_first_and_sys_path_is_left_alone(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # What a program started in that folder would import.
        shadow = tmp_path / "colorsys.py"
        shadow.write_text("# shadow")
        monkeypatch.delitem(sys.modules, "colorsys", raising=False)
        path_before = sys.path.copy()

        report = trace_import("colorsys", from_folder=str(tmp_path))

        assert report.resolved_path is not None
        assert os.path.samefile(report.resolved_path, shadow)
        assert [s.shadowed_module for s in report.shadows] == ["colorsys"]
        assert (report.search_log[0].index, report.search_log[0].path) == (0, str(tmp_path))
        assert sys.path == path_before

    def test_from_folder_already_on_sys_path_is_not_searched_twice(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        (tmp_path / "colorsys.py").write_text("# shadow")
        monkeypatch.syspath_prepend(str(tmp_path))
        spelled_differently = os.path.join(str(tmp_path), "sub", "..")

        report = trace_import("colorsys", from_folder=spelled_differently, verbose=True)

        hits = [e for e in report.search_log if e.candidate and e.candidate.endswith("colorsys.py")]
        assert len([e for e in hits if os.path.samefile(e.path, tmp_path)]) == 1

    def test_sys_path_is_restored_when_the_traced_package_raises(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        pkg = tmp_path / "boom_from_folder_xyz"
        pkg.mkdir()
        (pkg / "__init__.py").write_text("raise RuntimeError('side effect ran')")
        path_before = sys.path.copy()

        report = trace_import("boom_from_folder_xyz.sub", from_folder=str(tmp_path))

        assert report.error is not None
        assert "RuntimeError" in report.error
        assert sys.path == path_before


class TestProvidedBy:
    """Test which installed distribution a traced module belongs to."""

    def test_names_the_distribution_that_owns_the_module(self, fake_site: Path) -> None:
        # The install name ("Fake-Dist.XYZ") differs from the import name ("fakemod_xyz").
        (fake_site / "fakemod_xyz").mkdir()
        (fake_site / "fakemod_xyz" / "__init__.py").write_text("")
        fake_dist(
            fake_site,
            "Fake-Dist.XYZ",
            "1.2.3",
            record=("fakemod_xyz/__init__.py,sha256=abc,0",),
            installer="uv",
        )
        fake_dist(fake_site, "needs-fake", "0.1", requires=("fake_dist-xyz>=1.0",))
        fake_dist(fake_site, "unrelated", "2.0", record=("unrelated/__init__.py,,",))

        report = trace_import("fakemod_xyz")

        assert report.module_type == ModuleType.THIRD_PARTY
        assert report.provided_by == [
            ProvidingPackage(
                name="Fake-Dist.XYZ", version="1.2.3", installer="uv", required_by=["needs-fake"]
            )
        ]

    def test_requirement_of_an_optional_extra_does_not_count(self, fake_site: Path) -> None:
        (fake_site / "fakemod_xyz.py").write_text("")
        fake_dist(fake_site, "fakemod-xyz", "1.0", record=("fakemod_xyz.py,sha256=abc,0",))
        fake_dist(fake_site, "always-needs", "1.0", requires=("fakemod-xyz (>=1.0)",))
        fake_dist(
            fake_site,
            "sometimes-needs",
            "1.0",
            requires=('fakemod-xyz ; extra == "dev"', "fakemod-xyz-other"),
        )

        [package] = trace_import("fakemod_xyz").provided_by

        assert package.required_by == ["always-needs"]
        assert package.installer is None

    def test_owner_declared_in_top_level_txt(self, fake_site: Path) -> None:
        (fake_site / "fakemod_xyz.py").write_text("")
        fake_dist(fake_site, "old-style", "0.9", top_level=("fakemod_xyz", "other"))

        assert [p.name for p in trace_import("fakemod_xyz").provided_by] == ["old-style"]

    def test_file_with_a_longer_name_is_not_mistaken_for_the_module(self, fake_site: Path) -> None:
        (fake_site / "fakemod_xyz.py").write_text("")
        fake_dist(fake_site, "lookalike", "1.0", record=("fakemod_xyz_extra/__init__.py,,",))

        assert trace_import("fakemod_xyz").provided_by == []

    def test_compiled_module_is_matched_by_its_file_name(self, fake_site: Path) -> None:
        import importlib.machinery

        suffix = importlib.machinery.EXTENSION_SUFFIXES[0]
        (fake_site / f"fakemod_xyz{suffix}").write_text("")
        fake_dist(fake_site, "compiled", "3.1", record=(f"fakemod_xyz{suffix},sha256=abc,0",))

        assert [p.name for p in trace_import("fakemod_xyz").provided_by] == ["compiled"]

    def test_local_file_hiding_an_installed_package_has_no_provider(
        self, tmp_path: Path, fake_site: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        (fake_site / "fakemod_xyz.py").write_text("")
        fake_dist(fake_site, "fakemod-xyz", "1.0", record=("fakemod_xyz.py,,",))
        project = tmp_path / "project"
        project.mkdir()
        (project / "fakemod_xyz.py").write_text("# shadow")
        monkeypatch.syspath_prepend(str(project))

        report = trace_import("fakemod_xyz")

        assert report.module_type == ModuleType.LOCAL
        assert report.provided_by == []

    def test_stdlib_module_has_no_provider(self) -> None:
        assert trace_import("json").provided_by == []

    def test_only_the_distribution_that_installed_the_file_is_named(self, fake_site: Path) -> None:
        # Two distributions share the namespace package "nsroot_xyz"; one of them owns "sub".
        for part in ("sub", "other"):
            (fake_site / "nsroot_xyz" / part).mkdir(parents=True)
            (fake_site / "nsroot_xyz" / part / "__init__.py").write_text("")
        fake_dist(fake_site, "owner-of-sub", "1.0", record=("nsroot_xyz/sub/__init__.py,,",))
        fake_dist(fake_site, "owner-of-other", "1.0", record=("nsroot_xyz/other/__init__.py,,",))

        report = trace_import("nsroot_xyz.sub")

        assert [p.name for p in report.provided_by] == ["owner-of-sub"]

    def test_namespace_package_names_every_distribution_in_it(self, fake_site: Path) -> None:
        for part in ("sub", "other"):
            (fake_site / "nsroot_xyz" / part).mkdir(parents=True)
            (fake_site / "nsroot_xyz" / part / "__init__.py").write_text("")
        fake_dist(fake_site, "owner-of-sub", "1.0", record=("nsroot_xyz/sub/__init__.py,,",))
        fake_dist(fake_site, "owner-of-other", "1.0", record=("nsroot_xyz/other/__init__.py,,",))
        fake_dist(fake_site, "unrelated", "1.0", record=("nsroot_xyz_more/__init__.py,,",))

        report = trace_import("nsroot_xyz")

        assert [p.name for p in report.provided_by] == ["owner-of-other", "owner-of-sub"]

    def test_broken_metadata_folder_is_ignored(self, fake_site: Path) -> None:
        (fake_site / "fakemod_xyz.py").write_text("")
        fake_dist(fake_site, "fakemod-xyz", "1.0", record=("fakemod_xyz.py,,",))
        (fake_site / "broken-1.0.dist-info").mkdir()

        assert [p.name for p in trace_import("fakemod_xyz").provided_by] == ["fakemod-xyz"]

    def test_module_listed_after_other_files_in_record(self, fake_site: Path) -> None:
        (fake_site / "fakemod_xyz.py").write_text("")
        record = ("../../bin/some-tool,,", "fakemod_xyz.py,sha256=abc,0")
        fake_dist(fake_site, "late-entry", "1.0", record=record)

        assert [p.name for p in trace_import("fakemod_xyz").provided_by] == ["late-entry"]

    def test_module_with_capital_letters_finds_its_distribution(self, fake_site: Path) -> None:
        # Like PIL, OpenSSL or IPython. Paths are compared lower-cased on Windows.
        (fake_site / "FakeMod_XYZ.py").write_text("")
        fake_dist(fake_site, "fakemod-xyz", "1.0", record=("FakeMod_XYZ.py,,",))

        assert [p.name for p in trace_import("FakeMod_XYZ").provided_by] == ["fakemod-xyz"]

    @pytest.mark.skipif(os.name == "nt", reason="linked install layouts are POSIX only")
    def test_package_linked_into_site_packages(self, tmp_path: Path, fake_site: Path) -> None:
        # Homebrew, Nix and stow keep the files in a tree of their own and link them in.
        store = tmp_path / "Cellar" / "fakemod" / "1.0" / "lib" / "site-packages"
        (store / "fakemod_xyz").mkdir(parents=True)
        (store / "fakemod_xyz" / "__init__.py").write_text("")
        info = fake_dist(store, "fakemod-xyz", "1.0", record=("fakemod_xyz/__init__.py,,",))
        (fake_site / "fakemod_xyz").symlink_to(store / "fakemod_xyz")
        (fake_site / info.name).symlink_to(info)

        assert [p.name for p in trace_import("fakemod_xyz").provided_by] == ["fakemod-xyz"]

    def test_to_dict_lists_the_providers(self, fake_site: Path) -> None:
        (fake_site / "fakemod_xyz.py").write_text("")
        fake_dist(fake_site, "fakemod-xyz", "1.0", record=("fakemod_xyz.py,,",), installer="pip")

        assert trace_import("fakemod_xyz").to_dict()["provided_by"] == [
            {"name": "fakemod-xyz", "version": "1.0", "installer": "pip", "required_by": []}
        ]


class TestTraceErrors:
    """Tracing must report problems, never crash on them."""

    def test_parent_package_that_raises_is_reported_not_raised(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        pkg = tmp_path / "boom_pkg_xyz"
        pkg.mkdir()
        (pkg / "__init__.py").write_text("raise RuntimeError('side effect ran')")
        (pkg / "sub.py").write_text("")
        monkeypatch.syspath_prepend(str(tmp_path))

        report = trace_import("boom_pkg_xyz.sub")

        assert report.module_type == ModuleType.NOT_FOUND
        assert report.resolved_path is None
        assert report.error is not None
        assert "RuntimeError" in report.error
        assert "side effect ran" in report.error

    @pytest.mark.skipif(
        os.name == "nt" or getattr(os, "geteuid", lambda: 0)() == 0,
        reason="needs POSIX permissions and a user who is not root",
    )
    def test_package_folder_that_cannot_be_entered_is_reported_not_raised(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # `sudo pip install` with a strict umask leaves folders only root may enter.
        pkg = tmp_path / "lockedpkg_xyz"
        pkg.mkdir()
        (pkg / "__init__.py").write_text("")
        pkg.chmod(0)
        monkeypatch.syspath_prepend(str(tmp_path))
        try:
            report = trace_import("lockedpkg_xyz", verbose=True)
        finally:
            pkg.chmod(0o755)

        assert report.module_name == "lockedpkg_xyz"

    @pytest.mark.parametrize("name", [".foo", "", "a..b", "not a module", "foo/bar", "foo."])
    def test_invalid_module_name_is_reported_not_raised(self, name: str) -> None:
        report = trace_import(name)
        assert report.module_type == ModuleType.NOT_FOUND
        assert report.resolved_path is None
        assert report.error


class TestTraceSearchLog:
    """Test the search log."""

    def test_search_log_not_empty(self) -> None:
        report = trace_import("os", verbose=True)
        assert len(report.search_log) > 0

    def test_verbose_includes_more_entries(self) -> None:
        brief = trace_import("json")
        verbose = trace_import("json", verbose=True)
        assert len(verbose.search_log) >= len(brief.search_log)

    def test_found_entry_has_candidate(self) -> None:
        report = trace_import("json", verbose=True)
        found = [e for e in report.search_log if e.result == SearchResult.FOUND]
        assert len(found) >= 1
        assert found[0].candidate is not None

    def test_entries_record_their_position_in_the_search_path(self, tmp_path: Path) -> None:
        missing = str(tmp_path / "nope")
        entries = _find_candidates_on_path("nonexistent_xyz_999", [missing, str(tmp_path)])
        assert [(e.index, e.result) for e in entries] == [
            (0, SearchResult.SKIPPED),
            (1, SearchResult.NOT_FOUND),
        ]

    def test_brief_log_keeps_real_sys_path_positions(self) -> None:
        report = trace_import("pytest")
        found = [e for e in report.search_log if e.result == SearchResult.FOUND]
        assert found
        for entry in found:
            assert sys.path[entry.index] == entry.path


class TestTraceCached:
    """Test cache detection."""

    def test_cached_module(self) -> None:
        report = trace_import("os")
        assert report.is_cached is True

    def test_uncached_module(self) -> None:
        mod_name = "pywho.tracer"
        original = sys.modules.pop(mod_name, None)
        try:
            report = trace_import(mod_name)
            assert report.is_cached is False
        finally:
            if original is not None:
                sys.modules[mod_name] = original


class TestTraceReport:
    """Test the TraceReport dataclass."""

    def test_to_dict(self) -> None:
        d = trace_import("os").to_dict()
        assert d["module_name"] == "os"
        assert d["module_type"] == "stdlib"
        assert d["error"] is None
        assert {"resolved_path", "search_log", "shadows"} <= d.keys()

    def test_to_dict_search_log_carries_the_position(self) -> None:
        d = trace_import("pytest").to_dict()
        log = d["search_log"]
        assert isinstance(log, list)
        assert log
        assert all(isinstance(entry["index"], int) for entry in log)

    def test_to_dict_json_serializable(self) -> None:
        report = trace_import("json", verbose=True)
        d = report.to_dict()
        json_str = json.dumps(d)
        assert isinstance(json_str, str)


class TestClassifyModule:
    """Test module classification."""

    def test_missing_spec_is_not_found(self) -> None:
        assert _classify_module(None, None) == ModuleType.NOT_FOUND

    def test_builtin(self) -> None:
        assert _classify_module(_spec("built-in"), "built-in") == ModuleType.BUILTIN

    def test_frozen_without_a_source_file(self) -> None:
        assert _classify_module(_spec("frozen"), "frozen") == ModuleType.FROZEN

    @pytest.mark.parametrize("folder", ["site-packages", "dist-packages"])
    def test_installed_package_is_third_party(self, folder: str) -> None:
        path = f"/usr/lib/python3/{folder}/something/__init__.py"
        assert _classify_module(_spec(path), path) == ModuleType.THIRD_PARTY

    def test_file_in_the_stdlib_folder_is_stdlib(self) -> None:
        path = os.path.join(_STDLIB_DIR, "somethingweird.py")
        assert _classify_module(_spec(path), path) == ModuleType.STDLIB

    def test_stdlib_name_outside_the_stdlib_folder_is_local(self) -> None:
        path = "/home/user/project/json.py"
        assert _classify_module(_spec(path), path) == ModuleType.LOCAL

    def test_local_module(self) -> None:
        path = "/home/user/project/mymod.py"
        assert _classify_module(_spec(path), path) == ModuleType.LOCAL


class TestResolvedPath:
    """Test which file or folder a module spec is reported as."""

    @pytest.mark.parametrize(
        ("origin", "filename", "locations", "want"),
        [
            ("/site/requests/__init__.py", None, ["/site/requests"], "/site/requests/__init__.py"),
            ("built-in", None, None, "built-in"),
            # Frozen stdlib modules (Python 3.11+) know the file they were compiled from.
            ("frozen", "/usr/lib/python3.12/os.py", None, "/usr/lib/python3.12/os.py"),
            ("frozen", None, None, "frozen"),
            # A namespace package has no file; its first folder stands in for it.
            (None, None, ["/site/google", "/other/google"], "/site/google"),
            (None, None, None, None),
        ],
    )
    def test_resolved_path(
        self,
        origin: str | None,
        filename: str | None,
        locations: list[str] | None,
        want: str | None,
    ) -> None:
        spec = SimpleNamespace(
            origin=origin,
            loader_state=SimpleNamespace(filename=filename),
            submodule_search_locations=locations,
        )
        assert _resolved_path(spec) == want  # type: ignore[arg-type]


class TestDetectShadows:
    """Test shadow detection logic."""

    def test_no_shadow_with_single_found(self) -> None:
        stdlib_json = "/usr/lib/python3.12/json/__init__.py"
        log = [
            PathSearchEntry(
                path="/usr/lib/python3.12",
                result=SearchResult.FOUND,
                candidate=stdlib_json,
            ),
            PathSearchEntry(path="/tmp", result=SearchResult.NOT_FOUND),
        ]
        assert _detect_shadows("json", log) == []

    @pytest.mark.parametrize("folder", ["site-packages", "dist-packages"])
    def test_local_file_shadows_installed_package(self, folder: str) -> None:
        installed = f"/usr/lib/python3/{folder}/requests/__init__.py"
        log = [
            PathSearchEntry(
                path="/project",
                result=SearchResult.FOUND,
                candidate="/project/requests.py",
            ),
            PathSearchEntry(
                path=f"/usr/lib/python3/{folder}",
                result=SearchResult.FOUND,
                candidate=installed,
            ),
        ]
        shadows = _detect_shadows("requests", log)
        assert [s.shadow_path for s in shadows] == ["/project/requests.py"]
        assert installed in shadows[0].description

    def test_stdlib_winner_not_flagged(self) -> None:
        log = [
            PathSearchEntry(
                path=_STDLIB_DIR,
                result=SearchResult.FOUND,
                candidate=f"{_STDLIB_DIR}/json/__init__.py",
            ),
            PathSearchEntry(
                path="/other",
                result=SearchResult.FOUND,
                candidate="/other/json.py",
            ),
        ]
        assert _detect_shadows("json", log) == []

    def test_file_that_python_skips_is_not_a_shadow(self) -> None:
        # Frozen modules like `os` win over any file on sys.path.
        stdlib_os = os.path.join(_STDLIB_DIR, "os.py")
        log = [
            PathSearchEntry(
                path="/project",
                result=SearchResult.FOUND,
                candidate="/project/os.py",
            ),
            PathSearchEntry(
                path=_STDLIB_DIR,
                result=SearchResult.FOUND,
                candidate=stdlib_os,
            ),
        ]
        assert _detect_shadows("os", log, stdlib_os) == []

    def test_built_in_module_cannot_be_shadowed_by_files(self) -> None:
        # `time` is compiled into Python: no file on sys.path is ever used for it.
        log = [
            PathSearchEntry(
                path="/project",
                result=SearchResult.FOUND,
                candidate="/project/time.py",
            ),
            PathSearchEntry(
                path="/other",
                result=SearchResult.FOUND,
                candidate="/other/time.py",
            ),
        ]
        assert _detect_shadows("time", log, "built-in") == []

    def test_shadow_with_none_candidates(self) -> None:
        log = [
            PathSearchEntry(
                path="/a",
                result=SearchResult.FOUND,
                candidate=None,
            ),
            PathSearchEntry(
                path="/b",
                result=SearchResult.FOUND,
                candidate=None,
            ),
        ]
        assert _detect_shadows("requests", log) == []


class TestFindCandidates:
    """Test path search candidate finding."""

    def test_nondir_path_is_skipped(self, tmp_path: Path) -> None:
        fake_path = str(tmp_path / "nonexistent")
        entries = _find_candidates_on_path("os", [fake_path])
        assert len(entries) == 1
        assert entries[0].result == SearchResult.SKIPPED

    def test_empty_string_entry_when_the_current_folder_is_gone(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def deleted_folder() -> str:
            raise FileNotFoundError("the current folder was deleted")

        monkeypatch.setattr(os, "getcwd", deleted_folder)

        entries = _find_candidates_on_path("os", [""])

        assert [(e.path, e.result) for e in entries] == [("", SearchResult.SKIPPED)]

    def test_empty_string_uses_cwd(self, tmp_path: Path) -> None:
        entries = _find_candidates_on_path("nonexistent_xyz_999", [""])
        assert len(entries) == 1
        assert entries[0].result == SearchResult.NOT_FOUND

    @pytest.mark.parametrize("file_name", ["fakemod.pyc", "fakemod/__init__.pyc"])
    def test_finds_module_that_exists_only_as_bytecode(
        self, tmp_path: Path, file_name: str
    ) -> None:
        # Python imports a sourceless .pyc; the search log must see it too.
        target = tmp_path / file_name
        target.parent.mkdir(exist_ok=True)
        target.write_bytes(b"")

        [entry] = _find_candidates_on_path("fakemod", [str(tmp_path)])

        assert entry.result == SearchResult.FOUND
        assert entry.candidate == str(target)

    def test_extension_module_wins_over_source_in_the_same_folder(self, tmp_path: Path) -> None:
        import importlib.machinery

        suffix = importlib.machinery.EXTENSION_SUFFIXES[0]
        (tmp_path / "fakemod.py").write_text("")
        (tmp_path / f"fakemod{suffix}").write_text("")

        [entry] = _find_candidates_on_path("fakemod", [str(tmp_path)])

        assert entry.candidate == str(tmp_path / f"fakemod{suffix}")

    @pytest.mark.parametrize("file_name", ["FAKEMOD.py", "FAKEMOD/__init__.py"])
    def test_name_that_differs_only_in_case_is_not_a_hit(
        self, tmp_path: Path, file_name: str
    ) -> None:
        # Python's import is case-sensitive, also on a disk that is not (Windows, macOS).
        target = tmp_path / file_name
        target.parent.mkdir(exist_ok=True)
        target.write_text("")

        [entry] = _find_candidates_on_path("fakemod", [str(tmp_path)])

        assert entry.result == SearchResult.NOT_FOUND

    def test_finds_extension_module(self, tmp_path: Path) -> None:
        import importlib.machinery

        if importlib.machinery.EXTENSION_SUFFIXES:
            ext = importlib.machinery.EXTENSION_SUFFIXES[0]
            (tmp_path / f"fakemod{ext}").write_text("")
            entries = _find_candidates_on_path("fakemod", [str(tmp_path)])
            assert any(e.result == SearchResult.FOUND for e in entries)


class TestUnreadableFiles:
    """Folders and metadata that cannot be read are skipped, never raised."""

    def test_folder_that_cannot_be_listed_has_no_candidate(self, tmp_path: Path) -> None:
        assert _candidate_in(str(tmp_path / "missing"), "json") is None

    def test_record_that_is_not_text_is_skipped(self, fake_site: Path) -> None:
        (fake_site / "fakemod_xyz.py").write_text("")
        info = fake_dist(fake_site, "fakemod-xyz", "1.0", record=())
        (info / "RECORD").write_bytes(b"fakemod_xyz.py,,\n\xff\xfe broken\n")

        assert trace_import("fakemod_xyz").provided_by == []
