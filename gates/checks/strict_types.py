"""Gate: no Python file turns strict type checking off for itself."""

import re
import subprocess
import sys
from pathlib import Path

LOOSENED = re.compile(r"^\s*#\s*pyright:\s*(basic|standard|off|report\w+\s*=).*", re.MULTILINE)


def find(text: str) -> list[str]:
    """Return the comments that loosen the checks for a whole file."""
    return [found[0].strip() for found in LOOSENED.finditer(text)]


def main() -> int:
    """Check every tracked Python file."""
    listed = subprocess.run(["git", "ls-files", "-z", "*.py"], capture_output=True, text=True, check=True).stdout
    problems = [f"{name}: {line}" for name in listed.split("\0")[:-1] for line in find(Path(name).read_text("utf-8"))]
    for problem in problems:
        print(f"{problem}: fix the types instead of turning the check off", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
