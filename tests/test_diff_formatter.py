"""Tests for the diff formatter."""

from __future__ import annotations

from pywho.diff_formatter import format_diff
from pywho.differ import EnvDiff, FieldChange, PackageChange


class TestDiffFormatter:
    """Test terminal formatting of a snapshot comparison."""

    def test_names_both_snapshots(self) -> None:
        output = format_diff(EnvDiff([], [], True), "mine.json", "theirs.json")
        assert "A: mine.json" in output
        assert "B: theirs.json" in output

    def test_no_differences(self) -> None:
        output = format_diff(EnvDiff([], [], True), "a.json", "b.json")
        assert "No differences." in output
        assert "Packages" not in output

    def test_changed_fields_show_both_values(self) -> None:
        diff = EnvDiff(
            fields=[
                FieldChange("interpreter.version", "3.12.3", "3.11.9"),
                FieldChange("pip_version", "24.0", None),
            ],
            packages=[],
            packages_compared=True,
        )
        output = format_diff(diff, "a.json", "b.json")
        assert "interpreter.version: 3.12.3 -> 3.11.9" in output
        assert "pip_version: 24.0 -> (none)" in output
        assert "No differences." not in output

    def test_packages_are_grouped_by_kind_of_difference(self) -> None:
        diff = EnvDiff(
            fields=[],
            packages=[
                PackageChange("idna", "3.7", None),
                PackageChange("requests", "2.31.0", "2.32.3"),
                PackageChange("rich", None, "13.7.0"),
            ],
            packages_compared=True,
        )
        lines = [line.strip() for line in format_diff(diff, "a.json", "b.json").splitlines()]
        assert lines[lines.index("Only in A (1)") + 1] == "idna 3.7"
        assert lines[lines.index("Only in B (1)") + 1] == "rich 13.7.0"
        assert lines[lines.index("Different version (1)") + 1] == "requests 2.31.0 -> 2.32.3"

    def test_package_with_an_empty_version_is_still_shown(self) -> None:
        diff = EnvDiff([], [PackageChange("foo", "1.0", "")], True)
        lines = [line.strip() for line in format_diff(diff, "a.json", "b.json").splitlines()]
        assert lines[lines.index("Different version (1)") + 1] == "foo 1.0 ->"

    def test_says_when_packages_could_not_be_compared(self) -> None:
        output = format_diff(EnvDiff([], [], False), "a.json", "b.json")
        assert "pywho --json --packages" in output

    def test_values_from_a_snapshot_cannot_rewrite_the_report(self) -> None:
        # A snapshot comes from someone else's machine.
        diff = EnvDiff(
            fields=[FieldChange("interpreter.version", "3.12\x1b[2K", "3.11")],
            packages=[PackageChange("evil\x1b[1A", "1.0", None)],
            packages_compared=True,
        )
        output = format_diff(diff, "a\x1b[2K.json", "b.json")
        assert "\x1b" not in output
        assert "evil\\x1b[1A 1.0" in output
