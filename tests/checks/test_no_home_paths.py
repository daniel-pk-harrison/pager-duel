"""The gate flags home folder paths that name a real user and leaves generic forms alone."""

import runpy
from pathlib import Path

import pytest

GATE = runpy.run_path(str(Path(__file__).resolve().parents[2] / "gates/checks/no_home_paths.py"))

# Built at run time, so this file holds no flagged path of its own: the gate reads every tracked file.
SLASH = "/"
BACKSLASH = chr(92)


def linux(name: str) -> str:
    return f"{SLASH}home/{name}"


def macos(name: str) -> str:
    return f"{SLASH}Users/{name}"


def windows(name: str) -> str:
    return f"C:{BACKSLASH}Users{BACKSLASH}{name}"


@pytest.mark.parametrize("path", [linux("alice"), macos("bob"), windows("carol"), f"C:{SLASH}Users{SLASH}dave"])
def test_home_path_is_caught(path: str) -> None:
    assert GATE["find"](f"{path}\n")


@pytest.mark.parametrize(
    "text",
    [
        "~/pager-duel\n",
        "$HOME/.config/pager-duel\n",
        f"{linux('user')}/pager-duel\n",
        f"{macos('User')}\n",
        f"{windows('user')}\n",
        f"{SLASH}home/<name>\n",
        f"{SLASH}home/" + "{username}\n",
    ],
)
def test_generic_forms_pass(text: str) -> None:
    assert not GATE["find"](text)
