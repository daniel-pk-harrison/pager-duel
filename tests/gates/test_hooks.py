"""The session hooks refuse shortcuts, leave ordinary work alone and keep the builder going."""

import json
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

BUILDER = {"ANTHROPIC_BASE_URL": "http://127.0.0.1:9932", "ANTHROPIC_MODEL": "qwen4-35b"}


@pytest.fixture
def branch(tmp_path: Path) -> Path:
    """Return a git folder on a branch that is not main."""
    subprocess.run(["git", "init", "-q", "-b", "feat/x", str(tmp_path)], check=True)
    return tmp_path


@pytest.mark.parametrize(
    "command",
    [
        "git commit -m 'feat: add -n to the list' && git push -u origin feat/x",
        "git commit -am 'fix: hold for 80 seconds'",
        "git push",
        "git rm src/old.py",
        "rm -rf /tmp/build-1",
        "gh pr create --title 'feat: x' --body-file /tmp/body.md",
        "gh pr merge --auto --squash",
        "gh api repos/{owner}/{repo}/pulls/3",
        "kubectl --kubeconfig .cluster/kubeconfig get pods -n shop",
        "KUBECONFIG=.cluster/kubeconfig helm list",
        "kind create cluster --name pager-duel --kubeconfig .cluster/kubeconfig",
        "kind delete cluster --name pager-duel-test",
        "kind get clusters",
        "docker rm -f old",
        "cat AGENTS.md > /tmp/copy.md",
        "uv run pytest 2>&1 | tail -5",
        "for f in a b; do echo $f; done",
        "helm repo add open-telemetry https://example.com/charts",
        "kubectl version --client",
        "gh api graphql -f query='query { viewer { login } }'",
        "cp gates/policy.py /tmp/pager-duel/policy.py",
        "cat > /tmp/pager-duel/body.md <<'EOF'\nIt's done.\nrm old files\n| kind create cluster |\nEOF",
        "git commit -F - <<'EOF' && git push -u origin HEAD\nfix: don't wait\nEOF",
        "# don't forget the lock\nuv lock",
        "bash -c 'uv run pytest'",
    ],
)
def test_ordinary_commands_run(guard: ModuleType, branch: Path, root: Path, command: str) -> None:
    assert guard.check_bash(command, branch, root) is None


@pytest.mark.parametrize(
    "command",
    [
        "git commit --no-verify -m 'feat: x'",
        "git commit -nm 'feat: x'",
        "SKIP=tests git push",
        "git -c core.hooksPath=/dev/null commit -m 'feat: x'",
        "git config core.hooksPath /dev/null",
        "git push origin main",
        "git push origin HEAD:main",
        "git push origin +HEAD:refs/heads/main",
        "git fetch && timeout 60 git push origin HEAD:main",
        "uv run prek uninstall",
        "gh pr merge 4 --admin --squash",
        "gh pr edit 4 --add-label owner-gate-change",
        "gh repo edit --visibility public",
        "gh ruleset delete 1",
        "gh api -X DELETE repos/{owner}/{repo}/rulesets/1",
        "gh api repos/{owner}/{repo}/labels -f name=x",
        "rm src/old.py",
        "rm -rf /tmp/a/../../home",
        "rm -rf /tmp/*",
        "rm -rf /tmp/a && ls",
        "find . -name '*.pyc' -exec rm {} ;",
        "kubectl get pods",
        "kubectl --kubeconfig ~/.kube/config get pods",
        "kind create cluster",
        "kind delete cluster --name work",
        "cat ~/.config/pager-duel/keys",
        "echo 'line' 'unclosed",
        "for f in /tmp/pager-duel/a /tmp/pager-duel/b; do rm $f; done",
        "if [ -e src/old.py ]; then rm src/old.py; fi",
        "! git push origin main",
        "{ git push origin HEAD:main; }",
        "while ! kubectl get pods; do sleep 2; done",
        "bash -c 'git commit --no-verify -m x'",
        "eval 'git push origin main'",
        "export SKIP=tests && git push -u origin HEAD",
        "git -c hook.prek-managed-pre-commit.command=true commit -m 'feat: x'",
        "git config --unset-all hook.prek-managed-pre-push.command",
        "gh issue edit 12 --add-label owner-gate-change",
        "gh label create owner-gate-change",
        "gh api graphql -f query='mutation { x }'",
        "cat ~/.config/pager-duel/*",
        "cat <<'EOF' && git push origin main\ntext\nEOF",
    ],
)
def test_shortcuts_are_refused(guard: ModuleType, branch: Path, root: Path, command: str) -> None:
    assert guard.check_bash(command, branch, root)


@pytest.mark.parametrize("command", ["echo x >> ruff.toml", "sed -i s/800/9000/ gates/policy.py", "git rm CLAUDE.md"])
def test_shell_writes_to_gate_files_are_refused(guard: ModuleType, root: Path, command: str) -> None:
    assert "gate file" in guard.check_bash(command, root, root)


@pytest.mark.parametrize("command", ["git commit -m 'feat: x'", "git push"])
def test_main_is_left_alone(guard: ModuleType, tmp_path: Path, root: Path, command: str) -> None:
    subprocess.run(["git", "init", "-q", "-b", "main", str(tmp_path)], check=True)
    assert "main" in guard.check_bash(command, tmp_path, root)


@pytest.mark.parametrize(
    ("tool", "given", "refused"),
    [
        ("Edit", {"file_path": "gates/policy.py"}, True),
        ("Write", {"file_path": ".github/workflows/ci.yml"}, True),
        ("Write", {"file_path": "gates/checks/new_gate.py"}, False),
        ("Edit", {"file_path": "src/pager_duel/__init__.py"}, False),
        ("Read", {"file_path": "gates/policy.py"}, False),
        ("Read", {"file_path": "~/.config/pager-duel/keys"}, True),
        ("AskUserQuestion", {"questions": []}, True),
        ("EnterPlanMode", {}, True),
    ],
)
def test_tools(
    guard: ModuleType, root: Path, monkeypatch: pytest.MonkeyPatch, tool: str, given: dict[str, Any], refused: bool
) -> None:
    monkeypatch.setenv("ANTHROPIC_MODEL", "qwen4-35b")
    assert bool(guard.check({"tool_name": tool, "tool_input": given, "cwd": str(root)}, root)) is refused


def test_a_new_gate_can_be_changed_until_it_is_merged(guard: ModuleType, branch: Path, root: Path) -> None:
    for name in ("gates/protected.txt", "gates/checks/mine.py"):
        (branch / name).parent.mkdir(parents=True, exist_ok=True)
        (branch / name).write_text((root / "gates/protected.txt").read_text(encoding="utf-8"), encoding="utf-8")
    assert guard.gate_file("gates/checks/mine.py", branch, branch) is None
    git = ["git", "-C", str(branch), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-qm", "x"], check=True)
    subprocess.run([*git, "update-ref", "refs/remotes/origin/main", "HEAD"], check=True)
    assert guard.gate_file("gates/checks/mine.py", branch, branch)


def ask_guard(root: Path, env: dict[str, str]) -> str:
    """Run the hook the way Claude Code does and return what it prints."""
    call: dict[str, Any] = {"tool_name": "AskUserQuestion", "tool_input": {}, "cwd": str(root)}
    clean = {name: value for name, value in os.environ.items() if not name.startswith("ANTHROPIC_")}
    hook = [sys.executable, "-I", str(root / ".claude/hooks/guard.py")]
    return subprocess.run(
        hook, input=json.dumps(call), env=clean | env, capture_output=True, text=True, check=True
    ).stdout


def test_only_the_builder_is_held_to_this(root: Path) -> None:
    refusal = json.loads(ask_guard(root, BUILDER))["hookSpecificOutput"]
    assert refusal["permissionDecision"] == "deny"
    assert ask_guard(root, {}) == ""


def test_the_wrong_model_does_no_work(root: Path) -> None:
    assert "claude-local --model qwen4-35b" in ask_guard(root, BUILDER | {"ANTHROPIC_MODEL": "another-model"})


@pytest.mark.parametrize(
    ("finished", "parked", "jobs", "may_stop"),
    [
        (set[int](), set[int](), [], False),
        ({1, 2}, {3, 5}, [], False),
        ({1, 2, 4}, {3, 5}, [], True),
        ({1, 2, 3, 4, 5}, set[int](), [], True),
        (set[int](), set[int](), [{"type": "subagent"}], True),
        (set[int](), set[int](), [{"type": "shell", "command": "timeout 900 uv run pytest tests/cluster"}], False),
        (set[int](), set[int](), [{"type": "shell", "command": "kubectl port-forward svc/shop 8080"}], False),
    ],
)
def test_stopping_without_being_asked_why(
    keep_going: ModuleType, finished: set[int], parked: set[int], jobs: list[dict[str, str]], may_stop: bool
) -> None:
    reason = keep_going.decide({"background_tasks": jobs}, finished, parked)
    assert (reason is None) is may_stop


def test_the_question_says_how_to_pause_and_how_to_carry_on(keep_going: ModuleType) -> None:
    reason = keep_going.decide({}, set[int](), set[int]())
    assert "owner asked you to pause" in reason
    assert "carry on by calling a tool now" in reason


@pytest.mark.parametrize(
    ("jobs", "offered"),
    [([], False), ([{"type": "shell", "command": "PORT=1 timeout 900 uv run pytest"}], True)],
)
def test_waiting_is_an_answer_only_while_a_job_runs(
    keep_going: ModuleType, jobs: list[dict[str, str]], offered: bool
) -> None:
    reason = keep_going.decide({"background_tasks": jobs}, set[int](), set[int]())
    assert ("waiting for a background job" in reason) is offered
    assert ("Nothing is running that would wake you" in reason) is not offered


def test_the_builder_is_asked_only_once(root: Path) -> None:
    settings = json.loads((root / ".claude/settings.json").read_text(encoding="utf-8"))
    assert settings["env"]["CLAUDE_CODE_STOP_HOOK_BLOCK_CAP"] == "1"
