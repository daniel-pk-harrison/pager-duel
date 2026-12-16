"""Gate: no tracked text file holds the home folder path of a real person."""

import re
import subprocess
import sys
from pathlib import Path

# The repository root, so the gate reads the whole repository wherever it is run from.
ROOT = Path(__file__).resolve().parents[2]

# ~/ and $HOME name no one, so they need no check. These stand-ins are made-up examples, not people.
STAND_INS = frozenset(
    {
        "user",
        "username",
        "yourname",
        "your-name",
        "your_name",
        "someone",
        "placeholder",
        "example",
        "foo",
        "bar",
        "test",
        "sample",
    }
)

# One pattern, so a path is reported once: the drive-letter part covers Windows with either separator.
PATTERN = re.compile(r"(?:/home/|[A-Za-z]:[/\\]Users[/\\]|/Users/)(\w+)")


def find(text: str) -> list[str]:
    """Return the home folder paths in text that name someone."""
    return [match[0] for match in PATTERN.finditer(text) if match[1].lower() not in STAND_INS]


def scan(root: Path) -> list[str]:
    """Return the problems in every tracked text file under root."""
    listed = subprocess.run(["git", "ls-files", "-z"], capture_output=True, text=True, check=True, cwd=root).stdout
    problems: list[str] = []
    for name in listed.split("\0")[:-1]:
        try:
            text = (root / name).read_text("utf-8")
        except OSError, UnicodeDecodeError:  # binary, or gone before we looked
            continue
        problems += [f"{name}: {hit}" for hit in find(text)]
    return problems


def main() -> int:
    """Check every tracked file that is text."""
    problems = scan(ROOT)
    for problem in problems:
        print(f"{problem}: a home folder path names a real person; write ~/ or $HOME or /home/user", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
