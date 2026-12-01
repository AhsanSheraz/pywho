"""Tests for the doctor formatter."""

from __future__ import annotations

from pywho.doctor import CheckResult, Status
from pywho.doctor_formatter import format_doctor


class TestDoctorFormatter:
    """Test terminal formatting of doctor results."""

    def test_each_status_gets_its_tag(self) -> None:
        output = format_doctor(
            [
                CheckResult("venv", Status.FAIL, "wrong Python is running"),
                CheckResult("env-vars", Status.WARN, "PYTHONPATH is set"),
                CheckResult("packages", Status.OK, "no duplicate packages"),
                CheckResult("pth-files", Status.INFO, "one .pth file runs code"),
            ]
        )
        assert "[FAIL] wrong Python is running" in output
        assert "[WARN] PYTHONPATH is set" in output
        assert "[ OK ] no duplicate packages" in output
        assert "[INFO] one .pth file runs code" in output

    def test_details_follow_their_check(self) -> None:
        output = format_doctor(
            [
                CheckResult("env-vars", Status.WARN, "PYTHONPATH is set", ["PYTHONPATH=/old/libs"]),
                CheckResult("packages", Status.OK, "no duplicate packages"),
            ]
        )
        lines = output.splitlines()
        check_line = next(i for i, line in enumerate(lines) if "PYTHONPATH is set" in line)
        assert lines[check_line + 1].strip() == "PYTHONPATH=/old/libs"

    def test_summary_counts_problems_and_warnings(self) -> None:
        output = format_doctor(
            [
                CheckResult("venv", Status.FAIL, "a"),
                CheckResult("env-vars", Status.WARN, "b"),
                CheckResult("sys-path", Status.WARN, "c"),
                CheckResult("pth-files", Status.INFO, "d"),
            ]
        )
        assert "1 problem, 2 warnings" in output

    def test_summary_when_nothing_is_wrong(self) -> None:
        output = format_doctor(
            [
                CheckResult("venv", Status.OK, "a"),
                CheckResult("pth-files", Status.INFO, "d"),
            ]
        )
        assert "No problems found." in output

    def test_paths_in_results_cannot_rewrite_the_report(self) -> None:
        output = format_doctor(
            [CheckResult("sys-path", Status.WARN, "could not run: /x\x1b[2K", ["/gone\x1b[1A"])]
        )
        assert "\x1b" not in output
        assert "[WARN]" in output
