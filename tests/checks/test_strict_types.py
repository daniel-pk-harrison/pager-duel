"""The gate catches files that loosen type checking and leaves the rest alone."""

import runpy
from pathlib import Path

import pytest

GATE = runpy.run_path(str(Path(__file__).resolve().parents[2] / "gates/checks/strict_types.py"))


@pytest.mark.parametrize("setting", ["basic", "standard", "reportUnknownMemberType=false"])
def test_loosened_file_is_caught(setting: str) -> None:
    assert GATE["find"](f"import os\n# pyright: {setting}\n")


@pytest.mark.parametrize("text", ["# pyright: strict\n", "x = call()  # pyright: ignore[reportArgumentType]\n"])
def test_other_comments_pass(text: str) -> None:
    assert not GATE["find"](text)
