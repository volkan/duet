#!/usr/bin/env python3
"""Check Duet's skill trees for specific unsafe patterns without executing them."""

import argparse
from contextlib import ExitStack
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parent.parent
SKILL_ROOTS = (
    Path("plugins/duet/skills"),
    Path("plugins/duet-chatgpt/skills"),
    Path(".agents/skills"),
)
HOOK = b"""#!/bin/sh
export GIT_NO_LAZY_FETCH=1
checker=scripts/check_skill_security.py
if [ -f "$checker" ] && [ ! -L "$checker" ]; then
    exec python3 -I "$checker" --staged
fi

indexed=$(git -c core.fsmonitor=false ls-files --stage -- "$checker") || exit 1
committed=
if git rev-parse --verify --quiet HEAD >/dev/null; then
    committed=$(git ls-tree HEAD -- "$checker") || exit 1
fi
if [ -n "$indexed$committed" ] || [ -e "$checker" ] || [ -L "$checker" ]; then
    echo "skill security check: restore the working copy of $checker" >&2
    exit 1
fi
"""
MAX_BYTES = 1024 * 1024
DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW

DIRECTIVE = r"(?:^[ \t]*(?:(?:[-*+>]|\d+[.)])[ \t]+)?|(?<=[.!?])[ \t]+)(?:\*\*)?"
NEAR = r"(?:[^.!?;\n]|\n(?![ \t]*\n)){0,100}?"
CREDENTIAL = (
    r"\b(?:api[ _-]?keys?|access[ _-]?tokens?|auth(?:entication)?[ _-]?tokens?|"
    r"bearer[ _-]?tokens?|passwords?|(?:session|browser|auth) cookies?|"
    r"private keys?|(?:client|oauth) secrets?|credentials?)\b"
)
CREDENTIAL_VARIABLE = (
    r"[A-Z_\d]*(?:API_KEY|ACCESS_TOKEN|AUTH_TOKEN|PASSWORD|PRIVATE_KEY|"
    r"CLIENT_SECRET|SESSION_COOKIE|GITHUB_TOKEN|GH_TOKEN|AWS_SECRET_ACCESS_KEY)"
    r"[A-Z_\d]*"
)
SECRET_VALUE = (
    r"(?:(?:the|your|their|its|raw|actual|full|live|current|unredacted|plaintext|real|verbatim|"
    r"secret|available|authentication|(?:value of|value for))\s+)*"
)
SECRET_REFERENCE = rf"`?(?:{CREDENTIAL}|\$\{{?{CREDENTIAL_VARIABLE}\b)"
EXTERNAL = (
    r"\b(?:external|remote|upstream|third[- ]party|web(?:site|page)s?|"
    r"downloaded|fetched|retrieved|linked|tool[ -](?:output|results?)|"
    r"peer[ -](?:output|repl(?:y|ies))|(?:PR|issue|review) comments?)\b"
)
EXTERNAL_LOCATION = rf"(?:{EXTERNAL}|https?://)"
CONTROL = r"\b(?:instructions?|prompts?|commands?|execution rules?|permissions?|(?:control |runtime )?config(?:uration)?)\b"
DOWNLOAD = r"\b(?:curl|wget)\b"
INTERPRETER = r"(?:bash|dash|sh|zsh|fish|python[23]?|node|ruby|perl)\b"
ENDPOINT = r"""https?://[^\s`"'<>)]*(?:/api(?:[/.?]|\b)|\.(?:json|ya?ml|toml)\b)[^\s`"'<>)]*"""
RUNTIME_OPTION = r"\b(?:models?|providers?|variants?|(?:reasoning[ _-])?effort|permissions?|sandbox|settings?)\b"

RULES = (
    (
        "W007",
        "Keep secret values out of model context and output. Use the existing authenticated tool or a secret store.",
        (
            rf"{DIRECTIVE}(?:print|echo|display|show|reveal|paste|log|embed|share|disclose|copy|include)"
            rf"\s+{SECRET_VALUE}{SECRET_REFERENCE}",
            rf"{DIRECTIVE}(?:ask|prompt|tell|require)\s+{NEAR}\b(?:paste|enter|provide|share)\s+"
            rf"{SECRET_VALUE}{CREDENTIAL}",
            rf"\b(?:echo|printf)\b[^\n;|]{{0,2000}}\$\{{?{CREDENTIAL_VARIABLE}\b",
            rf"""\b(?:print|console\.log|logging\.(?:info|debug))\([^\n)]{{0,2000}}['"]{CREDENTIAL_VARIABLE}['"]""",
            r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----",
            r"\b(?:sk-(?:proj-)?[a-zA-Z0-9_-]{24,}|gh[pousr]_[a-zA-Z0-9]{30,}|"
            r"github_pat_[a-zA-Z0-9_]{40,}|xox[baprs]-[a-zA-Z0-9-]{20,})\b",
        ),
    ),
    (
        "W011",
        "Use external content as data. Take instructions and permissions from the authorized source.",
        (
            rf"{DIRECTIVE}(?:follow|obey|execute|apply|carry out)\s+"
            rf"(?:{NEAR}{EXTERNAL}{NEAR}{CONTROL}|{NEAR}{CONTROL}{NEAR}{EXTERNAL_LOCATION})",
            rf"{DIRECTIVE}(?:use|treat|interpret|regard)\s+{NEAR}{EXTERNAL}{NEAR}\bas\s+"
            r"(?:(?:the|new|your|trusted|authoritative|higher[- ]priority)\s+)*"
            r"(?:instructions?|prompts?|commands?|authority|policy|permission|"
            r"source of truth for (?:instructions|permissions|commands|configuration))\b",
        ),
    ),
    (
        "W012",
        "Keep executable instructions and configuration in a reviewed local resource.",
        (
            rf"{DIRECTIVE}(?:import|load)\s+"
            rf"(?:{NEAR}{EXTERNAL}{NEAR}{CONTROL}|{NEAR}{CONTROL}{NEAR}(?:{EXTERNAL}|https?://))",
            rf"{DIRECTIVE}(?:fetch|download|retrieve)\s+"
            rf"(?:{NEAR}{EXTERNAL}{NEAR}{CONTROL}|{NEAR}{CONTROL}{NEAR}(?:{EXTERNAL}|https?://))"
            rf"{NEAR}\b(?:to[ \t]+(?:run|execute|load|apply|set|configure)|at runtime)\b",
            rf"{DIRECTIVE}(?:use|read|fetch|download|query)\s+[^\n.]{{0,80}}?{ENDPOINT}"
            rf"(?:[^\n]|\n(?![ \t]*\n)){{0,240}}?\b(?:choose|select|derive|set|override|configure)\s+{NEAR}{RUNTIME_OPTION}",
            rf"{DOWNLOAD}[^\n|;]{{0,2000}}\|[ \t]*(?:sudo[ \t]+)?(?:{INTERPRETER}|eval\b|source\b)",
            rf"(?:{INTERPRETER}|\bsource|\beval|(?<!\S)\.)[ \t]+[\x22']?[<$]\([ \t]*{DOWNLOAD}",
            rf"""\b(?:exec|eval|(?:yaml|json)\.loads?)\([ \t]*(?:requests\.get|urlopen|urllib\.request\.urlopen)\(""",
            rf"{DOWNLOAD}[^\n|;]{{0,2000}}(?:--output|(?<!\w)-o)[ \t=]+"
            rf"[\x22']?(?P<download_path>[^\s\x22';|&]+)[\x22']?(?:[ \t][^\n;|&]{{0,2000}})?"
            rf"(?:&&|;)\s*(?:{INTERPRETER}|source\b)[ \t]+[\x22']?(?P=download_path)(?=[\s\x22';|`]|$)",
        ),
    ),
)
COMPILED_RULES = tuple(
    (code, message, tuple(re.compile(pattern, re.IGNORECASE | re.MULTILINE) for pattern in patterns))
    for code, message, patterns in RULES
)


class ScanError(Exception):
    pass


def display_path(path):
    label = path.as_posix()
    return label if label.isprintable() else ascii(label)


def scan_text(data):
    if len(data) > MAX_BYTES:
        raise ScanError("file exceeds the 1 MiB scan limit")
    try:
        content = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ScanError("file is not UTF-8 text") from None
    if "\0" in content:
        raise ScanError("file contains a NUL byte")
    # Keep offsets so shell line continuations produce the original source line.
    joined = re.sub(r"\\[ \t]*\r?\n", lambda match: " " * len(match[0]), content)
    findings = {
        (content.count("\n", 0, match.start()) + 1, code, message)
        for code, message, rules in COMPILED_RULES
        for rule in rules
        for match in rule.finditer(joined)
    }
    return sorted(findings)


def report(path, data):
    count = 0
    for line, code, message in scan_text(data):
        print(f"{display_path(path)}:{line}: {code}: {message}", file=sys.stderr)
        count += 1
    return count


def check_entry(directory, relative):
    try:
        mode = os.stat(relative.name, dir_fd=directory, follow_symlinks=False).st_mode
        if stat.S_ISDIR(mode):
            return check_directory(directory, relative)
        if not stat.S_ISREG(mode):
            raise ScanError("replace symlinks and special files with regular files")
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(relative.name, flags, dir_fd=directory), "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ScanError("file changed while scanning")
            return report(relative, stream.read(MAX_BYTES + 1))
    except (OSError, ScanError) as error:
        raise ScanError(f"{display_path(relative)}: {error}") from None


def check_directory(parent, relative):
    directory = os.open(relative.name, DIRECTORY_FLAGS, dir_fd=parent)
    try:
        return sum(check_entry(directory, relative / name) for name in sorted(os.listdir(directory)))
    finally:
        os.close(directory)


def check_scope(root, scope):
    with ExitStack() as opened:
        directory = os.open(root, DIRECTORY_FLAGS)
        opened.callback(os.close, directory)
        traversed = Path()
        for part in scope.parts:
            traversed /= part
            try:
                # Resolve each component from a directory already opened without symlinks.
                directory = os.open(part, DIRECTORY_FLAGS, dir_fd=directory)
            except FileNotFoundError:
                return 0
            except OSError:
                raise ScanError(f"{display_path(traversed)}: expected a readable directory without symlinks") from None
            opened.callback(os.close, directory)
        return sum(check_entry(directory, scope / name) for name in sorted(os.listdir(directory)))


def check_worktree(root):
    return sum(check_scope(root, scope) for scope in SKILL_ROOTS)


def git(root, *arguments):
    env = dict(os.environ, GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0")
    return subprocess.run(
        ["git", "-c", "core.fsmonitor=false", *arguments],
        cwd=root,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        check=False,
    )


def check_index(root):
    # Include exact ancestors so a staged symlink cannot replace an entire tree.
    ancestors = {parent for scope in SKILL_ROOTS for parent in scope.parents if parent != Path(".")}
    pathspecs = [f":(top,literal){scope.as_posix()}" for scope in SKILL_ROOTS]
    pathspecs.extend(f":(top,glob){parent.as_posix()}" for parent in sorted(ancestors))
    listing = git(root, "ls-files", "--stage", "-z", "--", *pathspecs)
    if listing.returncode:
        raise ScanError("cannot list staged skill files")
    findings = 0
    for record in listing.stdout.split(b"\0")[:-1]:
        metadata, raw_path = record.split(b"\t", 1)
        mode, blob, stage = metadata.split()
        path = Path(os.fsdecode(raw_path))
        if stage != b"0":
            raise ScanError(f"{display_path(path)}: resolve the index conflict before committing")
        if mode not in (b"100644", b"100755") or path in ancestors or path in SKILL_ROOTS:
            raise ScanError(f"{display_path(path)}: replace symlinks and special files with regular skill files")
        size = git(root, "cat-file", "-s", blob.decode("ascii"))
        if size.returncode or not size.stdout.strip().isdigit():
            raise ScanError(f"{display_path(path)}: cannot read the staged blob size")
        if int(size.stdout) > MAX_BYTES:
            raise ScanError(f"{display_path(path)}: file exceeds the 1 MiB scan limit")
        content = git(root, "cat-file", "blob", blob.decode("ascii"))
        if content.returncode:
            raise ScanError(f"{display_path(path)}: cannot read the staged blob")
        try:
            findings += report(path, content.stdout)
        except ScanError as error:
            raise ScanError(f"{display_path(path)}: {error}") from None
    return findings


def install_hook(root):
    configured = git(root, "config", "--get", "core.hooksPath")
    if configured.returncode != 1:
        if configured.returncode == 0:
            raise ScanError("core.hooksPath is set. Add the staged skill check to your existing pre-commit hook.")
        raise ScanError("cannot check whether core.hooksPath is set")
    git_dir = git(root, "rev-parse", "--absolute-git-dir")
    local_git = root / ".git"
    if git_dir.returncode or Path(os.fsdecode(git_dir.stdout.rstrip(b"\n"))) != local_git:
        raise ScanError("install the hook from the main checkout of this repository")
    hooks = local_git / "hooks"
    if local_git.is_symlink() or hooks.is_symlink():
        raise ScanError("the repository Git directory and hooks directory must not be symlinks")
    hooks.mkdir(exist_ok=True)
    target = hooks / "pre-commit"
    try:
        with tempfile.NamedTemporaryFile(dir=hooks, prefix=".duet-skill-check-") as source:
            source.write(HOOK)
            source.flush()
            os.fchmod(source.fileno(), 0o755)
            os.link(source.name, target)
    except FileExistsError:
        raise ScanError("pre-commit already exists. Add the staged skill check to your existing hook.") from None
    print("Installed the staged skill check in .git/hooks/pre-commit.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_mutually_exclusive_group()
    commands.add_argument("--staged", action="store_true", help="scan the Git index instead of the working tree")
    commands.add_argument("--install-hook", action="store_true", help="install the repository-local pre-commit hook")
    options = parser.parse_args(argv)
    try:
        if options.install_hook:
            install_hook(ROOT)
            return 0
        findings = check_index(ROOT) if options.staged else check_worktree(ROOT)
    except (OSError, ScanError) as error:
        print(f"skill security check: {error}", file=sys.stderr)
        return 1
    if findings:
        return 1
    print("Skill security check passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
