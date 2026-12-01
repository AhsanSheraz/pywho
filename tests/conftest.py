"""Shared fixtures."""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

import pytest

from pywho._terminal import supports_color

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


@pytest.fixture
def fake_site(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """An empty site-packages folder placed first on sys.path."""
    site = tmp_path / "site-packages"
    site.mkdir()
    monkeypatch.syspath_prepend(str(site))
    return site


@pytest.fixture(autouse=True)
def _same_on_every_machine(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Keep the developer's shell out of the tests, and each test out of the next one."""
    monkeypatch.setenv("NO_COLOR", "1")
    for name in ("FORCE_COLOR", "PIPENV_ACTIVE", "POETRY_ACTIVE"):
        monkeypatch.delenv(name, raising=False)
    # `pywho trace` switches bytecode writing off for its process; put it back afterwards.
    monkeypatch.setattr(sys, "dont_write_bytecode", sys.dont_write_bytecode)
    loaded = set(sys.modules)
    supports_color.cache_clear()
    yield
    supports_color.cache_clear()
    for name in set(sys.modules) - loaded:
        if name.partition(".")[0].endswith("_xyz"):  # a package a test made in tmp_path
            del sys.modules[name]
