"""The gate flags home folder paths that name a real user and leaves generic forms alone."""

import runpy
import subprocess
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
def test_home_path_is_caught_once(path: str) -> None:
    assert GATE["find"](f"{path}\n") == [path]


def test_a_name_outside_ascii_is_caught() -> None:
    assert GATE["find"](f"{linux('Émile')}\n")


@pytest.mark.parametrize(
    "text",
    [
        "~/pager-duel\n",
        "$HOME/.config/pager-duel\n",
        f"{linux('user')}/pager-duel\n",
        f"{linux('user.name')}\n",
        f"{macos('User')}\n",
        f"{windows('user')}\n",
        f"{SLASH}home/<name>\n",
        f"{SLASH}home/" + "{username}\n",
    ],
)
def test_generic_forms_pass(text: str) -> None:
    assert not GATE["find"](text)


def test_scan_finds_a_leak_in_a_copy_of_the_repo(tmp_path: Path) -> None:
    """The gate reads the whole repository, not just the folder it happens to run from."""
    repo = tmp_path / "repo"
    (repo / "docs").mkdir(parents=True)
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    (repo / "docs" / "note.txt").write_text(f"{SLASH}home{SLASH}erin\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=repo, check=True)
    assert GATE["scan"](repo) == [f"docs/note.txt: {SLASH}home{SLASH}erin"]
