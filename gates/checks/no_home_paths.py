"""Gate: no tracked text file holds the home folder path of a real person."""

import re
import subprocess
import sys
from pathlib import Path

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

PATTERNS = (
    re.compile(r"/home/([A-Za-z0-9._-]+)"),
    re.compile(r"/Users/([A-Za-z0-9._-]+)"),
    re.compile(r"[A-Za-z]:[/\\]Users[/\\]([A-Za-z0-9._-]+)"),
)


def find(text: str) -> list[str]:
    """Return the home folder paths in text that name someone."""
    hits: list[str] = []
    for pattern in PATTERNS:
        hits += [match[0] for match in pattern.finditer(text) if match[1].lower() not in STAND_INS]
    return hits


def main() -> int:
    """Check every tracked file that is text."""
    listed = subprocess.run(["git", "ls-files", "-z"], capture_output=True, text=True, check=True).stdout
    problems: list[str] = []
    for name in listed.split("\0")[:-1]:
        try:
            text = Path(name).read_text("utf-8")
        except OSError, UnicodeDecodeError:  # binary, or gone before we looked
            continue
        problems += [f"{name}: {hit}" for hit in find(text)]
    for problem in problems:
        print(f"{problem}: a home folder path names a real person; write ~/ or $HOME or /home/user", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
