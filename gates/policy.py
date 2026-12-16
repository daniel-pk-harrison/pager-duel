"""Checks a pull request against the rules in docs/north-star.md that no linter covers.

    python3 gates/policy.py pr --base <sha> --number <n>     in CI, on a pull request
    python3 gates/policy.py main                             in CI, on a push to main
    python3 gates/policy.py message <file>                   git commit-msg hook

CI runs the copy from the base branch, so a pull request cannot loosen its own check.
Standard library only.
"""

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath

OWNER_LABEL = "owner-gate-change"
MAX_TITLE = 72
MAX_LINES = 800
TITLE = re.compile(r"(feat|fix|refactor|perf|docs|test|ci|build|chore|revert)(\([a-z0-9-]+\))?!?: \S.*")
CREDIT = re.compile(r"^Assisted-by: \S.*$", re.MULTILINE)
RECORD_PARTS = ("Review", "Check", "Response")
# Not counted in a pull request's size: files nobody reads line by line.
UNCOUNTED = ("uv.lock", "**/pnpm-lock.yaml", "**/recordings/**/*.json", "**/recordings/**/*.jsonl", "docs/reviews/**")
NEW_GATES = "gates/checks/**"
MILESTONE = re.compile(r"docs/milestones/([1-5])\.md")


@dataclass(slots=True)
class Change:
    """One file in the pull request. status is git's letter: A, M, D, T or R."""

    status: str
    path: str
    lines: int = 0


@dataclass(slots=True)
class PullRequest:
    """What GitHub says about the pull request."""

    title: str
    body: str
    labels: set[str] = field(default_factory=set[str])


def matches(path: str, globs: tuple[str, ...] | list[str]) -> bool:
    """Say whether path matches any of the globs."""
    return any(PurePosixPath(path).full_match(glob) for glob in globs)


def check_message(title: str, body: str) -> list[str]:
    """Check a commit message, or a pull request's title and description."""
    problems: list[str] = []
    if not TITLE.fullmatch(title):
        problems.append(f"title is not a conventional commit (`type(scope): message`): {title!r}")
    if len(title) > MAX_TITLE:
        problems.append(f"title is {len(title)} characters, the limit is {MAX_TITLE}")
    if not CREDIT.search(body):
        problems.append("no credit line: end with `Assisted-by: <model>`, or `Assisted-by: none`")
    return problems


def check_protected(changes: list[Change], protected: list[str], labels: set[str]) -> list[str]:
    """Protected files, and gates that already exist, change only with the owner's label."""
    if OWNER_LABEL in labels:
        return []
    return [
        f"{change.path} is a gate file: only the owner changes it. Open an issue instead"
        for change in changes
        if matches(change.path, protected) or (change.status != "A" and matches(change.path, [NEW_GATES]))
    ]


def check_size(changes: list[Change]) -> list[str]:
    """Keep pull requests small enough to review."""
    total = sum(change.lines for change in changes if not matches(change.path, UNCOUNTED))
    return [f"{total} changed lines, the limit is {MAX_LINES}: split it"] if total > MAX_LINES else []


def sections(text: str) -> dict[str, str]:
    """Split a review record into its parts. Other headings belong to the text under them."""
    parts = re.split(rf"^## +({'|'.join(RECORD_PARTS)}) *$", text, flags=re.MULTILINE)
    return dict(zip(parts[1::2], (part.strip() for part in parts[2::2]), strict=True))


def check_record(changes: list[Change], root: Path) -> list[str]:
    """Every pull request adds one review record with all three parts filled in."""
    added = [c.path for c in changes if c.status == "A" and matches(c.path, ["docs/reviews/*.md"])]
    if not added:
        return ["no review record: add docs/reviews/<topic>.md with the sections " + ", ".join(RECORD_PARTS)]
    problems: list[str] = []
    for path in added:
        found = sections((root / path).read_text(encoding="utf-8"))
        problems += [f"{path}: section `## {part}` is missing or empty" for part in RECORD_PARTS if not found.get(part)]
    return problems


def check_milestones(changes: list[Change], root: Path) -> list[str]:
    """A milestone is complete when its file points at the recording of a real match."""
    problems: list[str] = []
    for change in changes:
        found = MILESTONE.fullmatch(change.path)
        if not found or change.status != "A":
            continue
        number = int(found[1])
        text = (root / change.path).read_text(encoding="utf-8")
        recording = re.search(r"^Recording: `?(recordings/[^`\s]+)`?$", text, re.MULTILINE)
        if not recording or ".." in recording[1]:
            problems.append(f"{change.path}: needs a line `Recording: recordings/<file>`")
        elif not (root / recording[1]).is_file() or not (root / recording[1]).stat().st_size:
            problems.append(f"{change.path}: {recording[1]} is missing or empty")
        if not re.search(r"^Verdict: \S", text, re.MULTILINE):
            problems.append(f"{change.path}: needs a line `Verdict: <what the referee decided>`")
        if number == 1 and not any((root / "tests/cluster").glob("test_*.py")):
            problems.append("milestone 1 needs the scripted match on a small cluster, in tests/cluster/")
    return problems


def check_gate_name(root: Path) -> list[str]:
    """Only ci.yml may have a job called gate, because GitHub requires that name to merge."""
    return [
        f"{path.relative_to(root)}: only ci.yml may have a job called `gate`"
        for path in sorted((root / ".github/workflows").glob("*.y*ml"))
        if path.name != "ci.yml"
        and re.search(
            r"""^\s+["']?gate["']?:|name:\s*["']?gate["']?\s*$""", path.read_text(encoding="utf-8"), re.MULTILINE
        )
    ]


def check_pull_request(pull: PullRequest, changes: list[Change], protected: list[str], root: Path) -> list[str]:
    """Run every rule and return the problems in plain words."""
    return [
        *check_message(pull.title, pull.body),
        *check_protected(changes, protected, pull.labels),
        *check_size(changes),
        *check_record(changes, root),
        *check_milestones(changes, root),
        *check_gate_name(root),
    ]


def run(*args: str) -> str:
    """Run a command and return what it prints."""
    return subprocess.run(args, check=True, capture_output=True, text=True).stdout


def read_changes(base: str) -> list[Change]:
    """List the files changed since the branch left base. A rename counts as a delete and an add."""
    diff = ("git", "diff", "--no-renames", "-z", f"{base}...HEAD")
    names = run(*diff, "--name-status").split("\0")[:-1]
    changes = {path: Change(status[0], path) for status, path in zip(names[::2], names[1::2], strict=True)}
    for row in run(*diff, "--numstat").split("\0")[:-1]:
        added, deleted, path = row.split("\t", 2)
        changes[path].lines = 0 if added == "-" else int(added) + int(deleted)
    return list(changes.values())


def read_pull_request(number: int) -> PullRequest:
    """Ask GitHub, so a rerun sees an edited title, description or label."""
    data = json.loads(run("gh", "pr", "view", str(number), "--json", "title,body,labels"))
    return PullRequest(data["title"], data["body"], {label["name"] for label in data["labels"]})


def main() -> int:
    """Print each problem and return 1 if there is any."""
    parser = argparse.ArgumentParser(description="Check a pull request or commit against the project's rules.")
    modes = parser.add_subparsers(dest="mode", required=True)
    pr = modes.add_parser("pr")
    pr.add_argument("--base", required=True)
    pr.add_argument("--number", required=True, type=int)
    modes.add_parser("main")
    modes.add_parser("message").add_argument("file", type=Path)
    args = parser.parse_args()

    if args.mode == "pr":
        listed = run("git", "show", f"{args.base}:gates/protected.txt").splitlines()
        protected = [line.strip() for line in listed if line.strip() and not line.startswith("#")]
        problems = check_pull_request(read_pull_request(args.number), read_changes(args.base), protected, Path.cwd())
    else:
        text = run("git", "log", "-1", "--format=%B") if args.mode == "main" else args.file.read_text(encoding="utf-8")
        text = "\n".join(line for line in text.splitlines() if not line.startswith("#")).strip()
        title, _, body = text.partition("\n")
        if args.mode == "main":
            title = re.sub(r" \(#\d+\)$", "", title)  # GitHub adds the number when it squashes
        problems = check_message(title, body)

    for problem in problems:
        print(f"policy: {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
