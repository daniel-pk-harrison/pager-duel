"""PreToolUse hook: refuses the builder's calls that would skip a gate, stall the session or leave the project.

It applies only to the builder: a session whose model runs on this machine. Anyone else's
Claude Code session in this repo is left alone. It reads the command as written, so it
catches mistakes and shortcuts, not a determined bypass. CI checks the result either way.
Standard library only.
"""

import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path, PurePosixPath
from typing import Any

BUILDER_MODEL = "qwen4-35b"
LOCAL_SERVER = re.compile(r"https?://(127\.0\.0\.1|localhost)(:|/|$)")
KEY_FILE = re.compile(r"\.config/pager-duel\b")
KUBECONFIG = re.compile(r"(^|/)\.cluster/kubeconfig$")
CLUSTER = re.compile(r"pager-duel(-[a-z0-9-]+)?")
OWNER_LABEL = "owner-gate-change"
SEPARATORS = {"&&", "||", ";", "|", "&", "(", ")", "|&", "\n"}
KEYWORDS = {"!", "{", "}", "if", "then", "elif", "else", "while", "until", "do"}
SHELLS = {"bash", "sh", "zsh", "dash"}
WRAPPERS = {"watch", "env", "command", "nohup", "nice", "time", "timeout", "xargs", "sudo", "setsid", "stdbuf", "exec"}
HOOK_SETTINGS = ("core.hookspath", "hook.")
SKIPS = {"SKIP", "PREK_SKIP", "PREK_NO_VERIFY", "HUSKY"}  # variables that turn git hooks off
WRITERS = {"tee", "mv", "truncate", "chmod", "rm", "dd", "patch"}

HEREDOC = re.compile(r"(<<-?\s*(['\"]?)(\w+)\2[^\n]*)\n.*?\n\s*\3(?=\W|$)", re.DOTALL)
COMMENT = re.compile(r"^\s*#.*$", re.MULTILINE)
OFFLINE_HELM = {"repo", "search", "show", "version", "template", "lint", "package", "dependency"}

NO_HOOK_SKIPPING = "Git hooks are gates: they stay on. Fix what the hook complains about."
NO_QUESTIONS = (
    "Nobody is here to answer. docs/north-star.md is the owner's answer. Where it is silent, decide, write the "
    "decision and its reason in the design doc or the pull request, and carry on."
)
NO_DELETE = (
    "Only a delete on its own, of full paths inside /tmp, can run here (`rm -rf /tmp/build-1`: no wildcard, nothing "
    "joined to it). For a tracked file use `git rm`. Move any other file into a new folder in /tmp."
)
GATE_FILE = (
    " is a gate file that only the owner changes. If it is wrong, open an issue for the owner and carry on with "
    "other work. New gates go in a new file in gates/checks/."
)


def is_builder() -> bool:
    """Say whether this session's model runs on this machine."""
    return bool(LOCAL_SERVER.match(os.environ.get("ANTHROPIC_BASE_URL", "")))


def split(command: str) -> list[list[str]]:
    """Split a shell line into its simple commands. Raises ValueError when quotes do not match."""
    command = COMMENT.sub("", HEREDOC.sub(r"\1", command))  # text, not commands
    lexer = shlex.shlex(command.replace("\\\n", " ").replace("\n", " ; "), posix=True, punctuation_chars=";&|()<>")
    lexer.whitespace_split = True
    lexer.commenters = ""
    commands: list[list[str]] = [[]]
    for token in lexer:
        if token in SEPARATORS or set(token) <= {";"}:
            commands.append([])
        else:
            commands[-1].append(token)
    return [words for words in commands if words]


def unwrap(words: list[str]) -> tuple[dict[str, str], list[str]]:
    """Take leading VAR=value pairs, shell keywords and wrappers such as `timeout 5` off a command."""
    variables: dict[str, str] = {}
    rest = list(words)
    while rest:
        name, equals, value = rest[0].partition("=")
        if equals and name.isidentifier():
            variables[name] = value
            rest.pop(0)
        elif rest[0] in KEYWORDS:
            rest.pop(0)
        elif PurePosixPath(rest[0]).name in WRAPPERS or rest[:2] in (["uv", "run"], ["pnpm", "exec"]):
            rest = rest[2:] if rest[0] in {"uv", "pnpm"} else rest[1:]
            while rest and (rest[0].startswith("-") or re.fullmatch(r"\d+(\.\d+)?[smhd]?", rest[0])):
                rest.pop(0)
        else:
            break
    if rest:
        rest[0] = PurePosixPath(rest[0]).name
    return variables, rest


def option(words: list[str], *names: str) -> str | None:
    """Return the value of the first of these options, written `--x v` or `--x=v`."""
    for i, word in enumerate(words):
        for name in names:
            if word == name:
                return words[i + 1] if i + 1 < len(words) else ""
            if name.startswith("--") and word.startswith(f"{name}="):
                return word.partition("=")[2]
    return None


def read_globs(root: Path) -> list[str]:
    """Read the list of protected files."""
    lines = (root / "gates/protected.txt").read_text(encoding="utf-8").splitlines()
    return [line.strip() for line in lines if line.strip() and not line.startswith("#")]


def is_merged(name: str, root: Path) -> bool:
    """Say whether a file is on main: until then, the builder may still change its own new gate."""
    found = subprocess.run(
        ["git", "cat-file", "-e", f"origin/main:{name}"], cwd=root, capture_output=True, check=False, timeout=5
    )
    return found.returncode == 0


def gate_file(name: str, cwd: Path, root: Path) -> str | None:
    """Return the path inside the repo if name is a gate file the builder may not change."""
    if not name or name.startswith("-"):
        return None
    try:
        path = (cwd / Path(name).expanduser()).resolve().relative_to(root.resolve())
    except (ValueError, RuntimeError):  # outside the repo, or no such home folder
        return None
    inside = PurePosixPath(path)
    existing_gate = inside.full_match("gates/checks/**") and is_merged(str(inside), root)
    if existing_gate or any(inside.full_match(glob) for glob in read_globs(root)):
        return str(inside)
    return None


def on_main(cwd: Path) -> bool:
    """Say whether the checkout is on main."""
    found = subprocess.run(
        ["git", "branch", "--show-current"], cwd=cwd, capture_output=True, text=True, check=False, timeout=5
    )
    return found.stdout.strip() == "main"


def check_git(words: list[str], cwd: Path) -> str | None:
    """Refuse skipped hooks and anything that would change main directly."""
    args = words[1:]
    while args and args[0].startswith("-"):
        if args[0] == "-C" and len(args) > 1:
            cwd = cwd / args[1]
        if args[0] == "-c" and args[1:2] and args[1].lower().startswith(HOOK_SETTINGS):
            return NO_HOOK_SKIPPING
        args = args[2:] if args[0] in {"-C", "-c"} else args[1:]
    if not args:
        return None
    verb, rest = args[0], args[1:]
    flags = {word for word in rest if word.startswith("-")}
    short_n = verb == "commit" and any(
        re.fullmatch(r"-[a-zA-Z]*n[a-zA-Z]*", f) and not re.match(r"-[mFCc]", f) for f in flags
    )
    if (
        "--no-verify" in flags
        or short_n
        or (verb == "config" and any(w.lower().startswith(HOOK_SETTINGS) for w in rest))
    ):
        return NO_HOOK_SKIPPING
    if verb == "commit" and on_main(cwd):
        return "No commits on main. Start a branch first: `git switch -c <type>/<short-name>`."
    if verb == "push":
        targets = [
            word.rpartition(":")[2].removeprefix("refs/heads/").lstrip("+") for word in rest if word not in flags
        ]
        if "main" in targets[1:] or flags & {"--all", "--mirror"} or (len(targets) < 2 and on_main(cwd)):
            return "Nothing is pushed to main directly. Push a branch and open a pull request."
    return None


def check_gh(words: list[str]) -> str | None:
    """Refuse GitHub commands that get round the merge rule or change the repo's settings."""
    area, verb, rest = words[1:2], words[2:3], words[3:]
    if area == ["pr"] and verb == ["merge"] and "--admin" in rest:
        return "Merges wait for `gate`. Use `gh pr merge --auto --squash`."
    if OWNER_LABEL in " ".join(words) and verb not in (["list"], ["view"]):
        return f"Only the owner applies the label {OWNER_LABEL}."
    if area == ["repo"] and verb and verb[0] not in {"view", "list", "clone"}:
        return "Only the owner changes the repo's settings. Open an issue if one is needed."
    if (
        area
        and area[0] in {"secret", "variable", "ruleset", "auth"}
        and verb
        and verb[0] not in {"list", "view", "check", "status"}
    ):
        return "Only the owner changes the repo's settings. Open an issue if one is needed."
    if area == ["workflow"] and verb == ["disable"]:
        return "Workflows are gates: they stay on."
    if area == ["api"]:
        method = option(words, "-X", "--method")
        sends = any(re.match(r"(-f|-F|--field|--raw-field|--input)", word) for word in words)
        query = verb == ["graphql"] and not re.search(r"\bmutation\b", " ".join(words))
        if not query and ((method and method.upper() != "GET") or (sends and not method)):
            return "`gh api` is for reading here. Use `gh pr` and `gh issue` to write."
    return None


def check_cluster(variables: dict[str, str], words: list[str]) -> str | None:
    """Every cluster command names this project's own cluster."""
    offline = OFFLINE_HELM if words[0] == "helm" else {"kustomize"}
    if words[1:2] and (words[1] in offline or (words[1] == "version" and "--client" in words)):
        return None
    config = option(words, "--kubeconfig") or variables.get("KUBECONFIG", "")
    if words[0] == "kind":
        if words[1:2] not in (["create"], ["delete"], ["load"], ["export"]):
            return None
        name = option(words, "--name", "-n") or ""
        if not CLUSTER.fullmatch(name):
            return "Name this project's cluster: `--name pager-duel`, or a name that starts with `pager-duel-`."
        if words[1] not in {"create", "export"}:
            return None
    if not KUBECONFIG.search(config):
        return "Name this project's own cluster settings: `--kubeconfig .cluster/kubeconfig`. Never use the machine's."
    return None


def check_delete(raw: list[str], words: list[str], alone: bool) -> str | None:
    """Allow only a delete that runs without asking a person: alone, with full paths in /tmp."""
    if words[0] not in {"rm", "rmdir"} and not re.search(r"-exec(dir)? (\S*/)?rm(dir)? ", " ".join(words)):
        return None
    targets = [word for word in words[1:] if not word.startswith("-")]
    safe = all(re.fullmatch(r"/tmp/[\w@%+=:,./-]+", word) and ".." not in word for word in targets)
    return None if alone and raw == words and targets and safe else NO_DELETE


def check_writes(words: list[str], cwd: Path, root: Path) -> str | None:
    """Refuse a command that writes to a gate file."""
    names = [words[i + 1] for i, word in enumerate(words[:-1]) if ">" in word and set(word) <= {">", "&"}]
    edits = words[0] in {"sed", "perl"} and any(word.startswith("-i") for word in words)
    removes = words[0] == "git" and words[1:2] in (["rm"], ["mv"])
    if words[0] in {"cp", "install", "ln"}:
        names += words[-1:]
    elif words[0] in WRITERS or edits or removes:
        names += words[1:]
    for name in names:
        found = gate_file(name, cwd, root)
        if found:
            return found + GATE_FILE
    return None


def check_program(variables: dict[str, str], words: list[str], cwd: Path) -> str | None:
    """Apply the rules for the program being run."""
    match words[0]:
        case "git":
            return check_git(words, cwd)
        case "gh":
            return check_gh(words)
        case "kubectl" | "helm" | "kind" | "k9s":
            return check_cluster(variables, words)
        case "prek" | "pre-commit" if "uninstall" in words:
            return NO_HOOK_SKIPPING
        case _:
            return None


def check_bash(command: str, cwd: Path, root: Path) -> str | None:
    """Check every simple command in a shell line."""
    if KEY_FILE.search(command):
        return (
            "The key file is never read from a shell. The program reads it when a hosted run starts. "
            "To name its path in a document, use the Write or Edit tool."
        )
    try:
        commands = split(command)
    except ValueError:
        return "This command could not be read: check its quotes. For long text, write a file with the Write tool and pass its path."
    for raw in commands:
        variables, words = unwrap(raw)
        if SKIPS & variables.keys():
            return NO_HOOK_SKIPPING
        if not words:
            continue
        if words[0] in {"export", "declare", "typeset"} and SKIPS & {word.partition("=")[0] for word in words}:
            return NO_HOOK_SKIPPING
        inner = (
            " ".join(words[1:]) if words[0] == "eval" else option(words, "-c", "-lc") if words[0] in SHELLS else None
        )
        problem = (check_bash(inner, cwd, root) if inner else None) or (
            check_delete(raw, words, len(commands) == 1)
            or check_program(variables, words, cwd)
            or check_writes(words, cwd, root)
        )
        if problem:
            return problem
    return None


def check(call: dict[str, Any], root: Path) -> str | None:
    """Return why the call is refused, or None."""
    tool, given = call.get("tool_name"), call.get("tool_input", {})
    cwd = Path(call.get("cwd") or root)
    model = os.environ.get("ANTHROPIC_MODEL", "")
    if model != BUILDER_MODEL:
        return (
            f"This session runs {model or 'an unnamed model'}, and this project is built by {BUILDER_MODEL}. Do no work. "
            f"Tell the owner to quit and start again with `claude-local --model {BUILDER_MODEL}`."
        )
    if tool in {"AskUserQuestion", "EnterPlanMode", "ExitPlanMode"}:
        return NO_QUESTIONS
    if tool == "Bash":
        return check_bash(given.get("command", ""), cwd, root)
    name = given.get("file_path") or given.get("notebook_path") or ""
    if KEY_FILE.search(name):
        return "The key file is never opened in a session. The program reads it when a hosted run starts."
    if tool != "Read":
        found = gate_file(name, cwd, root)
        if found:
            return found + GATE_FILE
    return None


def main() -> None:
    """Read the call from stdin and print a refusal if there is one."""
    if not is_builder():
        return
    reason = check(json.load(sys.stdin), Path(__file__).resolve().parents[2])
    if reason:
        decision = {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}
        print(json.dumps({"hookSpecificOutput": decision}))


if __name__ == "__main__":
    main()
