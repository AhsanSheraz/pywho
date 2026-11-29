"""Tests for the shared terminal utilities."""

from __future__ import annotations

import os
from unittest.mock import MagicMock, patch

import pytest

from pywho._terminal import clean, colorize, supports_color

_COLOR_VARS = ("ANSICON", "WT_SESSION", "NO_COLOR", "FORCE_COLOR")


def _supports_color(*, tty: bool, **env: str) -> bool:
    """Ask supports_color() with only *env* color variables set."""
    clean = {k: v for k, v in os.environ.items() if k not in _COLOR_VARS}
    with (
        patch.dict(os.environ, {**clean, **env}, clear=True),
        patch("sys.stdout", new=MagicMock(isatty=lambda: tty)),
    ):
        return supports_color()


class TestSupportsColor:
    """Test ANSI color support detection."""

    def setup_method(self) -> None:
        supports_color.cache_clear()

    def teardown_method(self) -> None:
        supports_color.cache_clear()

    def test_tty_returns_true(self) -> None:
        assert _supports_color(tty=True) is True

    def test_no_terminal_returns_false(self) -> None:
        assert _supports_color(tty=False) is False

    @pytest.mark.parametrize("variable", ["WT_SESSION", "ANSICON"])
    def test_terminal_variable_does_not_color_redirected_output(self, variable: str) -> None:
        # `pywho > report.txt` inside Windows Terminal must stay plain text.
        assert _supports_color(tty=False, **{variable: "1"}) is False

    def test_no_color_disables_colors(self) -> None:
        assert _supports_color(tty=True, NO_COLOR="1") is False

    def test_empty_no_color_is_ignored(self) -> None:
        assert _supports_color(tty=True, NO_COLOR="") is True

    def test_force_color_enables_colors(self) -> None:
        assert _supports_color(tty=False, FORCE_COLOR="1") is True

    def test_empty_force_color_is_ignored(self) -> None:
        assert _supports_color(tty=False, FORCE_COLOR="") is False

    def test_no_color_takes_precedence_over_force_color(self) -> None:
        assert _supports_color(tty=True, NO_COLOR="1", FORCE_COLOR="1") is False


class TestClean:
    """Text taken from file names, snapshots and package metadata is not trusted."""

    @pytest.mark.parametrize(
        ("text", "want"),
        [
            ("plain path/with spaces", "plain path/with spaces"),
            ("Łódź-проект", "Łódź-проект"),
            ("gone\x1b[2K\x1b[1Aover", "gone\\x1b[2K\\x1b[1Aover"),
            ("two\nlines\r", "two\\x0alines\\x0d"),
            ("title\x9d0;evil\x07", "title\\x9d0;evil\\x07"),
        ],
    )
    def test_control_characters_are_shown_not_obeyed(self, text: str, want: str) -> None:
        assert clean(text) == want


class TestColorize:
    """Test text colorization."""

    @pytest.mark.parametrize("colors", [True, False])
    def test_escape_sequences_inside_the_text_are_defused(self, colors: bool) -> None:
        # A folder name must not be able to erase lines of the report.
        with patch("pywho._terminal.supports_color", return_value=colors):
            result = colorize("x\x1b[2K\x1b[1A", "\033[32m")
        assert "\x1b[2K" not in result
        assert "x\\x1b[2K\\x1b[1A" in result

    def test_colorize_with_color_support(self) -> None:
        with patch("pywho._terminal.supports_color", return_value=True):
            result = colorize("hello", "\033[32m")
            assert "\033[32m" in result
            assert "hello" in result
            assert "\033[0m" in result

    def test_colorize_without_color_support(self) -> None:
        with patch("pywho._terminal.supports_color", return_value=False):
            result = colorize("hello", "\033[32m")
            assert result == "hello"
