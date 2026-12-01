"""Tests for the trace formatter."""

from __future__ import annotations

from pywho.trace_formatter import format_trace
from pywho.tracer import (
    ModuleType,
    PathSearchEntry,
    ProvidingPackage,
    SearchResult,
    ShadowWarning,
    TraceReport,
    trace_import,
)


def _report(**overrides: object) -> TraceReport:
    fields: dict[str, object] = {
        "module_name": "requests",
        "resolved_path": "/site/requests/__init__.py",
        "module_type": ModuleType.THIRD_PARTY,
        "is_package": True,
        "is_cached": False,
        "submodule_of": None,
    }
    fields.update(overrides)
    return TraceReport(**fields)  # type: ignore[arg-type]


class TestTraceFormatter:
    """Test terminal formatting of trace reports."""

    def test_format_contains_module_name(self) -> None:
        report = trace_import("json")
        output = format_trace(report)
        assert "json" in output

    def test_format_contains_resolved_path(self) -> None:
        report = trace_import("os")
        output = format_trace(report)
        assert "Resolved to" in output

    def test_format_not_found(self) -> None:
        report = trace_import("nonexistent_xyz_99999")
        output = format_trace(report)
        assert "NOT FOUND" in output

    def test_format_shows_search_order(self) -> None:
        report = trace_import("json", verbose=True)
        output = format_trace(report)
        assert "Search order" in output

    def test_format_returns_string(self) -> None:
        report = trace_import("os")
        output = format_trace(report)
        assert isinstance(output, str)
        assert len(output) > 50

    def test_format_does_not_report_this_process_cache(self) -> None:
        # "Cached: Yes" only ever described pywho's own process, never the user's program.
        output = format_trace(_report(is_cached=True))
        assert "Cached" not in output


class TestTraceFormatterEdgeCases:
    """Test formatting for edge cases."""

    def test_format_with_shadow_warnings(self) -> None:
        report = _report(
            module_name="json",
            resolved_path="/tmp/json.py",
            module_type=ModuleType.LOCAL,
            is_package=False,
            shadows=[
                ShadowWarning(
                    shadow_path="/tmp/json.py",
                    shadowed_module="json",
                    description="'/tmp/json.py' shadows stdlib module 'json'",
                ),
            ],
        )
        output = format_trace(report)
        assert "WARNING: '/tmp/json.py' shadows stdlib module 'json'" in output

    def test_format_with_submodule(self) -> None:
        report = _report(
            module_name="os.path",
            resolved_path="/usr/lib/python3.12/posixpath.py",
            module_type=ModuleType.STDLIB,
            is_package=False,
            submodule_of="os",
        )
        output = format_trace(report)
        assert "Submodule of" in output
        assert "os" in output

    def test_format_shows_the_import_error(self) -> None:
        report = _report(
            resolved_path=None,
            module_type=ModuleType.NOT_FOUND,
            is_package=False,
            error="RuntimeError: side effect ran",
        )
        output = format_trace(report)
        assert "NOT FOUND" in output
        assert "RuntimeError: side effect ran" in output

    def test_format_numbers_entries_by_sys_path_position(self) -> None:
        report = _report(
            search_log=[
                PathSearchEntry(
                    path="/site",
                    result=SearchResult.FOUND,
                    candidate="/site/requests/__init__.py",
                    index=6,
                ),
            ],
        )
        output = format_trace(report)
        assert "[6] /site" in output
        assert "[0]" not in output

    def test_format_names_the_package_that_provides_the_module(self) -> None:
        report = _report(
            provided_by=[
                ProvidingPackage(
                    name="requests",
                    version="2.32.3",
                    installer="uv",
                    required_by=["httpie", "requests-toolbelt"],
                ),
            ],
        )
        output = format_trace(report)
        assert "Package:" in output
        assert "requests 2.32.3" in output
        assert "installed by uv" in output
        assert "required by httpie, requests-toolbelt" in output

    def test_format_shortens_a_long_required_by_list(self) -> None:
        dependants = [f"dep{n}" for n in range(8)]
        report = _report(
            provided_by=[
                ProvidingPackage(name="idna", version="3.7", installer=None, required_by=dependants)
            ],
        )
        output = format_trace(report)
        assert "required by dep0, dep1, dep2, dep3, dep4 and 3 more" in output
        assert "dep5" not in output
        assert "installed by" not in output

    def test_paths_cannot_rewrite_the_report(self) -> None:
        report = _report(
            module_name="json",
            resolved_path="/proj\x1b[2K/json.py",
            search_log=[
                PathSearchEntry(
                    path="/proj\x1b[2K",
                    result=SearchResult.FOUND,
                    candidate="/proj\x1b[2K/json.py",
                ),
                PathSearchEntry(path="/other\x1b[1A", result=SearchResult.NOT_FOUND, index=1),
            ],
        )
        assert "\x1b" not in format_trace(report)
