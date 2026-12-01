"""Tests for the scan formatter."""

from __future__ import annotations

from pathlib import Path

from pywho.scan_formatter import format_scan
from pywho.scanner import Severity, ShadowResult


def _shadow(path: str, name: str, shadows: str, severity: Severity) -> ShadowResult:
    return ShadowResult(
        path=Path(path),
        module_name=name,
        shadows=shadows,
        severity=severity,
    )


class TestScanFormatter:
    """Test terminal formatting of scan results."""

    def test_format_no_shadows(self) -> None:
        # The whole text: the blank lines around the message must stay line breaks.
        assert format_scan([], Path("/project")) == "\n  No shadows detected.\n"

    def test_format_high_severity(self) -> None:
        results = [_shadow("/project/math.py", "math", "stdlib", Severity.HIGH)]
        output = format_scan(results, Path("/project"))
        assert "HIGH" in output
        assert "1 shadow(s)" in output

    def test_format_medium_severity(self) -> None:
        results = [
            _shadow("/project/requests.py", "requests", "installed:requests", Severity.MEDIUM),
        ]
        output = format_scan(results, Path("/project"))
        assert "MEDIUM" in output

    def test_format_mixed_severities(self) -> None:
        results = [
            _shadow("/project/math.py", "math", "stdlib", Severity.HIGH),
            _shadow("/project/requests.py", "requests", "installed:requests", Severity.MEDIUM),
        ]
        output = format_scan(results, Path("/project"))
        assert "HIGH" in output
        assert "MEDIUM" in output
        assert "2 shadow(s)" in output

    def test_format_path_outside_root(self) -> None:
        results = [_shadow("/other/math.py", "math", "stdlib", Severity.HIGH)]
        output = format_scan(results, Path("/project"))
        assert "math.py" in output

    def test_folder_name_cannot_rewrite_the_report(self) -> None:
        # Escape sequences in a folder name could erase the [HIGH] line above them.
        hostile = "/project/x\x1b[2K\x1b[1A\rNo shadows detected./json.py"
        output = format_scan([_shadow(hostile, "json", "stdlib", Severity.HIGH)], Path("/project"))
        assert "\x1b" not in output
        assert "\r" not in output
        assert "[HIGH]" in output
