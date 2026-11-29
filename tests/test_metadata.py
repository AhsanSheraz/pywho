"""Tests for the shared reader of installed-package metadata."""

from __future__ import annotations

import importlib.metadata
from typing import TYPE_CHECKING

import pytest

from pywho._metadata import normalize_name, read_headers
from tests.helpers import fake_dist

if TYPE_CHECKING:
    from pathlib import Path


def _only_dist(folder: Path) -> importlib.metadata.Distribution:
    [dist] = importlib.metadata.distributions(path=[str(folder)])
    return dist


class TestReadHeaders:
    """Test reading the header block of a METADATA file."""

    def test_headers_are_keyed_by_lower_case_name(self, tmp_path: Path) -> None:
        fake_dist(tmp_path, "Some-Package", "1.2.3", requires=("idna>=3", 'rich ; extra == "cli"'))

        assert read_headers(_only_dist(tmp_path)) == {
            "metadata-version": ["2.1"],
            "name": ["Some-Package"],
            "version": ["1.2.3"],
            "requires-dist": ["idna>=3", 'rich ; extra == "cli"'],
        }

    def test_long_description_is_not_read_as_headers(self, tmp_path: Path) -> None:
        info = tmp_path / "pkg-1.0.dist-info"
        info.mkdir()
        (info / "METADATA").write_text("Name: pkg\nVersion: 1.0\n\nName: from-the-description\n")

        assert read_headers(_only_dist(tmp_path))["name"] == ["pkg"]

    def test_continuation_line_is_not_a_new_header(self, tmp_path: Path) -> None:
        # Old metadata folds long values onto indented lines.
        info = tmp_path / "pkg-1.0.dist-info"
        info.mkdir()
        (info / "METADATA").write_text(
            "Name: pkg\nSummary: first line\n        Name: still the summary\nVersion: 1.0\n"
        )

        headers = read_headers(_only_dist(tmp_path))

        assert headers["name"] == ["pkg"]
        assert headers["version"] == ["1.0"]

    def test_single_file_egg_info_is_read(self, tmp_path: Path) -> None:
        # Debian and Ubuntu install many system packages with one metadata file, no folder.
        (tmp_path / "PyYAML-5.3.1.egg-info").write_text(
            "Metadata-Version: 1.1\nName: PyYAML\nVersion: 5.3.1\n"
        )

        headers = read_headers(_only_dist(tmp_path))

        assert headers["name"] == ["PyYAML"]
        assert headers["version"] == ["5.3.1"]

    def test_folder_without_metadata_gives_no_headers(self, tmp_path: Path) -> None:
        (tmp_path / "broken-1.0.dist-info").mkdir()

        assert read_headers(_only_dist(tmp_path)) == {}

    def test_metadata_that_is_not_utf8_gives_no_headers(self, tmp_path: Path) -> None:
        info = tmp_path / "pkg-1.0.dist-info"
        info.mkdir()
        (info / "METADATA").write_bytes(b"Name: caf\xe9\nVersion: 1.0\n")

        assert read_headers(_only_dist(tmp_path)) == {}


class TestNormalizeName:
    """Test package-name comparison."""

    @pytest.mark.parametrize(
        ("name", "want"),
        [
            ("requests", "requests"),
            ("Typing_Extensions", "typing-extensions"),
            ("ruamel.yaml", "ruamel-yaml"),
            ("Foo__Bar-.baz", "foo-bar-baz"),
        ],
    )
    def test_normalize_name(self, name: str, want: str) -> None:
        assert normalize_name(name) == want
