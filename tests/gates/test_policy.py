"""The pull request rules let good changes through and name what is wrong with bad ones."""

from pathlib import Path
from types import ModuleType

import pytest

BODY = "Why it changed.\n\nAssisted-by: Qwen4-35B-A3B"
RECORD = "# Topic\n\n## Review\n\nOne finding.\n\n## Check\n\nConfirmed.\n\n## Response\n\nFixed.\n"


def write(root: Path, path: str, text: str) -> None:
    (root / path).parent.mkdir(parents=True, exist_ok=True)
    (root / path).write_text(text, encoding="utf-8")


@pytest.mark.parametrize(
    ("title", "body", "problem"),
    [
        ("feat(referee): judge by customer checks", BODY, None),
        ("fix!: drop the old recording format", BODY, None),
        ("Judge by customer checks", BODY, "conventional commit"),
        ("feat: " + "x" * 80, BODY, "the limit is 72"),
        ("feat: judge by customer checks", "Why it changed.", "no credit line"),
    ],
)
def test_message(policy: ModuleType, title: str, body: str, problem: str | None) -> None:
    problems = policy.check_message(title, body)
    assert len(problems) == (1 if problem else 0)
    assert problem is None or problem in problems[0]


@pytest.mark.parametrize(
    ("status", "path", "labels", "refused"),
    [
        ("M", "ruff.toml", set[str](), True),
        ("D", ".claude/hooks/guard.py", set[str](), True),
        ("M", "ruff.toml", {"owner-gate-change"}, False),
        ("A", "gates/checks/no_prints.py", set[str](), False),
        ("M", "gates/checks/no_prints.py", set[str](), True),
        ("M", "src/pager_duel/referee.py", set[str](), False),
    ],
)
def test_gate_files_need_the_owner(
    policy: ModuleType, root: Path, status: str, path: str, labels: set[str], refused: bool
) -> None:
    protected = (root / "gates/protected.txt").read_text(encoding="utf-8").splitlines()
    assert bool(policy.check_protected([policy.Change(status, path)], protected, labels)) is refused


def test_size_ignores_lockfiles_recordings_and_reviews(policy: ModuleType) -> None:
    generated = [
        policy.Change("A", path, 5000)
        for path in ("uv.lock", "recordings/m1.jsonl", "site/public/recordings/m1.json", "docs/reviews/a.md")
    ]
    assert not policy.check_size([policy.Change("M", "src/a.py", 800), *generated])
    assert policy.check_size([policy.Change("M", "src/a.py", 801)])
    assert policy.check_size([policy.Change("A", "src/pager_duel/recordings/reader.py", 801)])


def test_review_record_needs_all_three_parts(policy: ModuleType, tmp_path: Path) -> None:
    changes = [policy.Change("A", "docs/reviews/topic.md")]
    write(tmp_path, "docs/reviews/topic.md", RECORD)
    assert not policy.check_record(changes, tmp_path)
    write(tmp_path, "docs/reviews/topic.md", RECORD.replace("## Review\n", "## Review\n\n## Findings\n"))
    assert not policy.check_record(changes, tmp_path)
    write(tmp_path, "docs/reviews/topic.md", RECORD.replace("Confirmed.", ""))
    assert policy.check_record(changes, tmp_path) == ["docs/reviews/topic.md: section `## Check` is missing or empty"]
    assert "no review record" in policy.check_record([], tmp_path)[0]


def test_milestone_needs_a_recording_and_a_verdict(policy: ModuleType, tmp_path: Path) -> None:
    changes = [policy.Change("A", "docs/milestones/2.md")]
    write(tmp_path, "docs/milestones/2.md", "Recording: recordings/m2.jsonl\nVerdict: on-call won\n")
    assert "missing or empty" in policy.check_milestones(changes, tmp_path)[0]
    write(tmp_path, "recordings/m2.jsonl", "{}\n")
    assert not policy.check_milestones(changes, tmp_path)
    write(tmp_path, "docs/milestones/2.md", "Done.\n")
    assert len(policy.check_milestones(changes, tmp_path)) == 2


def test_first_milestone_needs_the_cluster_test(policy: ModuleType, tmp_path: Path) -> None:
    write(tmp_path, "docs/milestones/1.md", "Recording: recordings/m1.jsonl\nVerdict: on-call won\n")
    write(tmp_path, "recordings/m1.jsonl", "{}\n")
    changes = [policy.Change("A", "docs/milestones/1.md")]
    assert "tests/cluster/" in policy.check_milestones(changes, tmp_path)[0]
    write(tmp_path, "tests/cluster/test_match.py", "")
    assert not policy.check_milestones(changes, tmp_path)


def test_no_other_workflow_may_offer_the_gate_check(policy: ModuleType, tmp_path: Path) -> None:
    write(tmp_path, ".github/workflows/ci.yml", "jobs:\n  gate:\n")
    assert not policy.check_gate_name(tmp_path)
    write(tmp_path, ".github/workflows/pages.yml", "jobs:\n  publish:\n    name: gate\n")
    assert policy.check_gate_name(tmp_path)
