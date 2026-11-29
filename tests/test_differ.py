"""Tests for comparing two environment snapshots."""

from __future__ import annotations

import copy

import pytest

import pywho
from pywho.differ import EnvDiff, FieldChange, PackageChange, diff_reports

_REPORT: dict[str, object] = {
    "interpreter": {
        "executable": "/Users/dev/.venv/bin/python3",
        "version": "3.12.3",
        "version_info": "3.12.3",
        "implementation": "CPython",
        "compiler": "Clang 15.0.0",
        "architecture": "64-bit",
        "build_date": "main, Apr  9 2024",
    },
    "platform": {"system": "Darwin", "release": "24.1.0", "machine": "arm64"},
    "venv": {"is_active": True, "type": "uv", "path": "/Users/dev/.venv", "prompt": "proj"},
    "paths": {
        "prefix": "/Users/dev/.venv",
        "base_prefix": "/opt/homebrew",
        "exec_prefix": "/Users/dev/.venv",
        "sys_path": ["/Users/dev/proj"],
        "site_packages": ["/Users/dev/.venv/lib/python3.12/site-packages"],
    },
    "package_manager": "uv",
    "pip_version": "24.0",
    "packages": [
        {"name": "idna", "version": "3.7", "location": "/a"},
        {"name": "requests", "version": "2.31.0", "location": "/a"},
    ],
}


def _report(**sections: object) -> dict[str, object]:
    """A copy of the base snapshot with whole sections replaced."""
    report = copy.deepcopy(_REPORT)
    report.update(sections)
    return report


class TestDiffReports:
    """Test what counts as a difference between two snapshots."""

    def test_identical_snapshots(self) -> None:
        diff = diff_reports(_report(), _report())

        assert diff == EnvDiff(fields=[], packages=[], packages_compared=True)
        assert diff.has_differences is False

    def test_changed_fields_are_listed_in_report_order(self) -> None:
        other = _report(
            interpreter={**_REPORT["interpreter"], "version": "3.11.9"},  # type: ignore[dict-item]
            platform={"system": "Linux", "release": "24.1.0", "machine": "arm64"},
            pip_version=None,
        )

        diff = diff_reports(_report(), other)

        assert diff.fields == [
            FieldChange("interpreter.version", "3.12.3", "3.11.9"),
            FieldChange("platform.system", "Darwin", "Linux"),
            FieldChange("pip_version", "24.0", None),
        ]
        assert diff.has_differences is True

    def test_paths_are_not_compared(self) -> None:
        # Folder names differ on every machine; they would drown the real differences.
        other = _report(
            interpreter={**_REPORT["interpreter"], "executable": "C:\\venv\\python.exe"},  # type: ignore[dict-item]
            venv={"is_active": True, "type": "uv", "path": "C:\\venv", "prompt": "other"},
            paths={"prefix": "C:\\venv", "sys_path": [], "site_packages": []},
        )

        assert diff_reports(_report(), other).has_differences is False

    def test_package_differences(self) -> None:
        other = _report(
            packages=[
                {"name": "requests", "version": "2.32.3", "location": "/b"},
                {"name": "rich", "version": "13.7.0", "location": "/b"},
            ]
        )

        diff = diff_reports(_report(), other)

        assert diff.packages == [
            PackageChange("idna", "3.7", None),
            PackageChange("requests", "2.31.0", "2.32.3"),
            PackageChange("rich", None, "13.7.0"),
        ]
        assert diff.has_differences is True

    def test_package_names_are_compared_the_way_installers_do(self) -> None:
        mine = _report(packages=[{"name": "Typing_Extensions", "version": "4.12.0"}])
        theirs = _report(packages=[{"name": "typing-extensions", "version": "4.12.0"}])

        assert diff_reports(mine, theirs).packages == []

    def test_package_location_is_not_compared(self) -> None:
        other = _report(
            packages=[
                {"name": "idna", "version": "3.7", "location": "/elsewhere"},
                {"name": "requests", "version": "2.31.0", "location": "/elsewhere"},
            ]
        )

        assert diff_reports(_report(), other).has_differences is False

    @pytest.mark.parametrize("empty_side", ["first", "second", "both"])
    def test_snapshot_without_package_list_is_not_compared(self, empty_side: str) -> None:
        # `pywho --json` without --packages writes an empty list, not "nothing installed".
        first = _report(packages=[]) if empty_side in ("first", "both") else _report()
        second = _report(packages=[]) if empty_side in ("second", "both") else _report()

        diff = diff_reports(first, second)

        assert diff.packages == []
        assert diff.packages_compared is False
        assert diff.has_differences is False

    def test_environment_with_no_packages_is_compared_when_the_snapshot_says_so(self) -> None:
        # A fresh `uv venv` really has nothing installed; --packages records that it looked.
        fresh = _report(packages=[], packages_listed=True)
        after_install = _report(
            packages=[{"name": "six", "version": "1.17.0"}], packages_listed=True
        )

        diff = diff_reports(fresh, after_install)

        assert diff.packages == [PackageChange("six", None, "1.17.0")]
        assert diff.packages_compared is True

    def test_snapshot_that_says_packages_were_not_listed_is_not_compared(self) -> None:
        without = _report(packages=[], packages_listed=False)
        with_packages = _report(packages_listed=True)

        diff = diff_reports(without, with_packages)

        assert diff.packages == []
        assert diff.packages_compared is False

    def test_missing_sections_are_treated_as_unknown(self) -> None:
        older = {"interpreter": {"version": "3.12.3"}}

        diff = diff_reports(older, older)

        assert diff.has_differences is False

    @pytest.mark.parametrize("not_a_report", [{"hello": "world"}, [], "text", None])
    def test_something_that_is_not_a_snapshot_is_rejected(self, not_a_report: object) -> None:
        with pytest.raises(ValueError, match="pywho --json"):
            diff_reports(not_a_report, _report())  # type: ignore[arg-type]
        with pytest.raises(ValueError, match="pywho --json"):
            diff_reports(_report(), not_a_report)  # type: ignore[arg-type]

    def test_available_from_the_top_level_package(self) -> None:
        assert pywho.diff_reports is diff_reports
        assert pywho.EnvDiff is EnvDiff

    def test_to_dict(self) -> None:
        diff = EnvDiff(
            fields=[FieldChange("interpreter.version", "3.12.3", "3.11.9")],
            packages=[PackageChange("idna", "3.7", None)],
            packages_compared=True,
        )

        assert diff.to_dict() == {
            "fields": [{"name": "interpreter.version", "a": "3.12.3", "b": "3.11.9"}],
            "packages": [{"name": "idna", "a": "3.7", "b": None}],
            "packages_compared": True,
        }
