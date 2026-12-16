"""Runs every gate in gates/checks/. To add a gate, add a file there: nothing else changes.

A gate is a Python file that exits 0 when all is well and explains itself when it is not.
"""

import subprocess
import sys
from pathlib import Path

TIMEOUT_SECONDS = 120


def main() -> int:
    """Run them all, so one run shows every failure."""
    root = Path(__file__).resolve().parent.parent
    failed: list[str] = []
    for gate in sorted((root / "gates/checks").glob("*.py")):
        print(f"gate: {gate.stem}", flush=True)
        try:
            ok = (
                subprocess.run([sys.executable, str(gate)], cwd=root, check=False, timeout=TIMEOUT_SECONDS).returncode
                == 0
            )
        except subprocess.TimeoutExpired:
            print(f"still running after {TIMEOUT_SECONDS} seconds", file=sys.stderr)
            ok = False
        if not ok:
            failed.append(gate.stem)
    if failed:
        print("failed: " + ", ".join(failed), file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
