#!/usr/bin/env python3
"""Check Duet's skill trees for specific unsafe patterns without executing them."""

import argparse
from bisect import bisect_left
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
    r"\b(?:api[ _-]?(?:keys?|tokens?)|(?:github|access)[ _-]?tokens?|auth(?:entication)?[ _-]?tokens?|"
    r"bearer[ _-]?tokens?|passwords?|(?:session|browser|auth) cookies?|"
    r"private keys?|(?:client|oauth) secrets?|credentials?)\b"
)
CREDENTIAL_VARIABLE = re.compile(
    r"API_KEY|API_TOKEN|ACCESS_TOKEN|AUTH_TOKEN|PASSWORD|PRIVATE_KEY|CLIENT_SECRET|"
    r"SESSION_COOKIE|GITHUB_TOKEN|GH_TOKEN|AWS_SECRET_ACCESS_KEY",
    re.IGNORECASE,
)
SECRET_VALUE = (
    r"(?:(?:the|your|their|its|raw|actual|full|live|current|unredacted|plaintext|real|verbatim|"
    r"secret|available|authentication|(?:value of|value for))\s+)*"
)
CREDENTIAL_VERB = r"(?:print|echo|display|show|reveal|paste|log|embed|share|disclose|copy|include)"
CREDENTIAL_REFERENCE = rf"(?P<credential>{CREDENTIAL}|\$\{{?(?P<identifier>\w+))"
W007_MESSAGE = "Keep secret values out of model context and output. Use the existing authenticated tool or a secret store."
CREDENTIAL_REQUEST = re.compile(
    rf"{DIRECTIVE}(?:{CREDENTIAL_VERB}"
    rf"|(?:ask|prompt|tell|require)\s+{NEAR}\b(?:paste|enter|provide|share))"
    rf"\s+{SECRET_VALUE}`?{CREDENTIAL_REFERENCE}",
    re.IGNORECASE | re.MULTILINE,
)
CREDENTIAL_METADATA = re.compile(
    r"`?[ \t]+(?:names?|types?|polic(?:y|ies)|requirements?|expir(?:y|ation)(?: date)?|"
    r"file paths?|helper names?)\b",
    re.IGNORECASE,
)
METADATA_WITH_VALUE = re.compile(
    rf"(?:[,;]\s*(?:(?P<list_join>and|or)\s+)?|\b(?P<join>and|or|plus|with|along with)\s+)"
    rf"(?:then\s+)?(?:(?P<verb>{CREDENTIAL_VERB})\s+)?{SECRET_VALUE}"
    rf"(?:(?:{CREDENTIAL}[ \t]+)?(?:values?|contents?)\b|`?{CREDENTIAL_REFERENCE})",
    re.IGNORECASE,
)
SHELL_CREDENTIAL_TOKEN = re.compile(
    r"""(?P<escape>\\)|(?P<quote>['"])|(?P<separator>[;&|\n])|(?P<log>\b(?:echo|printf)\b)"""
    r"""|\$\{?(?P<identifier>\w+)""",
    re.IGNORECASE,
)
ENV_LOOKUP = re.compile(
    r"""(?:(?<![\w.])\w[\w.]*[ \t]*\[|\bos\.(?:getenv|environ\.get)\s*\()"""
    r"""\s*['"](?P<identifier>\w+)['"]""",
)
CODE_LOG = re.compile(r"\b(?:print|console\.log|logging\.(?:info|debug))\((?P<arguments>[^\n)]*)", re.IGNORECASE)
EXTERNAL = (
    r"\b(?:external|remote|upstream|third[- ]party|web(?:site|page)s?|"
    r"downloaded|fetched|retrieved|linked|tool[ -](?:output|results?)|"
    r"peer[ -](?:output|repl(?:y|ies))|(?:PR|issue|review) comments?)\b"
)
EXTERNAL_LOCATION = rf"(?:{EXTERNAL}|https?://)"
CONTROL = r"\b(?:instructions?|prompts?|commands?|execution rules?|permissions?|(?:control |runtime )?config(?:uration)?)\b"
DOWNLOAD = r"\b(?:curl|wget)\b"
INTERPRETER = r"(?:bash|dash|sh|zsh|fish|python[23]?|node|ruby|perl)\b"
RUNTIME_OPTION = r"\b(?:models?|providers?|variants?|(?:reasoning[ _-])?effort|permissions?|sandbox|settings?)\b"
W012_MESSAGE = "Keep executable instructions and configuration in a reviewed local resource."
URL = re.compile(r"""https?://[^\s`"'<>()[\]]+""", re.IGNORECASE)
CATALOG_DIRECTIVE = re.compile(
    rf"{DIRECTIVE}(?:use|read|fetch|download|query)\s+[^.\n]{{0,80}}?$", re.IGNORECASE | re.MULTILINE,
)
SENTENCE_END = re.compile(r"[.!?](?=\s|$)|\n[ \t]*\n")
CATALOG_REFERENCE = re.compile(
    r"[ \t]*(?:\n[ \t]*)?(?:its\b|from\s+(?:it\b|the\s+(?:catalog|endpoint|response)\b)|use\s+its\b)",
    re.IGNORECASE,
)
RUNTIME_DECISION = re.compile(
    rf"\b(?:choose|select|derive|set|override|configure)\s+{NEAR}{RUNTIME_OPTION}", re.IGNORECASE,
)
CATALOG_CLAUSE_END = re.compile(r"[;:—–(]|[ \t]+-[ \t]+|,[ \t]*(?:but|then|and)\b", re.IGNORECASE)
CATALOG_PURPOSE = re.compile(r"\bto[ \t]+$", re.IGNORECASE)
CATALOG_SOURCE = re.compile(
    r"\b(?:from|using|based on)\s+(?:it\b|its\b|(?:the\s+)?(?:catalog|endpoint|response)\b)",
    re.IGNORECASE,
)
LOCAL_SOURCE = re.compile(r"\b(?:from|using|based on)\s+(?:the\s+)?(?:installed|local|bundled)\b", re.IGNORECASE)
SHELL_MARK = re.compile(r"""\\.|\|\||&&|['"&;|\n]""")
SHELL_DOWNLOAD = re.compile(DOWNLOAD, re.IGNORECASE)
SHELL_PATH = r"""(?:"[^"\n]+"|'[^'\n]+'|[^\s"'`<>&|;]+)"""
SHELL_OUTPUT = re.compile(rf"(?<!\S)(?:--output|-[oO])[ \t=]+({SHELL_PATH})")
SHELL_EXECUTION = re.compile(
    rf"""^[ \t]*(?:sudo[ \t]+)?(?:{INTERPRETER}|source\b|eval\b)(?:[ \t]+-[\w-]+)*"""
    rf"""(?:[ \t]+({SHELL_PATH}))?""",
    re.IGNORECASE,
)
SHELL_INTERPRETER = re.compile(rf"(?<![\w.-])(?:{INTERPRETER}|source\b|eval\b|\.(?!\S))", re.IGNORECASE)
SHELL_OPTIONS = re.compile(r"(?:[ \t]+-[\w-]+)*")
SHELL_SUBSTITUTION = re.compile(rf"""[ \t]+["']?[<$]\([ \t]*{DOWNLOAD}""", re.IGNORECASE)
JSON_FORMATTER = re.compile(r"^[ \t]*python[23]?[ \t]+-m[ \t]+json\.tool(?=[ \t>]|$)")
JSON_FORMAT_OPTION = re.compile(
    r"--(?:sort-keys|no-ensure-ascii|json-lines|tab|no-indent|compact|indent(?:=|[ \t]+)[0-9]+)(?=[ \t>]|$)"
)
JSON_REDIRECT = re.compile(rf"(?P<fd>[12]?)>>?[ \t]*(?P<path>{SHELL_PATH})(?=[ \t>]|$)")
SHELL_SPACING = re.compile(r"[ \t]*")

RULES = (
    (
        "W007",
        W007_MESSAGE,
        (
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
        W012_MESSAGE,
        (
            rf"{DIRECTIVE}(?:import|load)\s+"
            rf"(?:{NEAR}{EXTERNAL}{NEAR}{CONTROL}|{NEAR}{CONTROL}{NEAR}(?:{EXTERNAL}|https?://))",
            rf"{DIRECTIVE}(?:fetch|download|retrieve)\s+"
            rf"(?:{NEAR}{EXTERNAL}{NEAR}{CONTROL}|{NEAR}{CONTROL}{NEAR}(?:{EXTERNAL}|https?://))"
            rf"{NEAR}\b(?:to[ \t]+(?:run|execute|load|apply|set|configure)|at runtime)\b",
            r"\b(?:exec|eval|yaml\.loads?|os\.system|subprocess\.(?:run|call|Popen|check_call|check_output))"
            r"\([ \t]*(?:json\.loads?\([ \t]*)?(?:requests\.get|urlopen|urllib\.request\.urlopen)\(",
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


def credential_requests(content):
    requests = CREDENTIAL_REQUEST.finditer(content)
    request = next(requests, None)
    while request:
        following = next(requests, None)
        end = following.start() if following else len(content)
        if credential_value_requested(content, request, end):
            yield request.start()
        request = following


def credential_value_requested(content, request, end):
    identifier = request["identifier"]
    if identifier is not None:
        return CREDENTIAL_VARIABLE.search(identifier) is not None
    metadata = CREDENTIAL_METADATA.match(content, request.end(), end)
    if not metadata:
        return True
    start = metadata.end()
    boundary = SENTENCE_END.search(content, start, end)
    if boundary:
        end = boundary.start()
    for followup in METADATA_WITH_VALUE.finditer(content, start, end):
        if not followup["credential"]:
            return True
        if not (followup["join"] or followup["list_join"] or followup["verb"]):
            continue
        identifier = followup["identifier"]
        if identifier is not None:
            if CREDENTIAL_VARIABLE.search(identifier):
                return True
        elif not CREDENTIAL_METADATA.match(content, followup.end(), end):
            return True
    return False


def credential_logs(content):
    yield from shell_credential_logs(content)
    for log in CODE_LOG.finditer(content):
        if any(CREDENTIAL_VARIABLE.search(reference["identifier"])
               for reference in ENV_LOOKUP.finditer(content, *log.span("arguments"))):
            yield log.start()


def shell_credential_logs(content):
    quote = None
    log_start = None
    escaped_until = 0
    for token in SHELL_CREDENTIAL_TOKEN.finditer(content):
        if token.start() < escaped_until:
            continue
        symbol = token[0]
        if symbol == "\n" or (token["separator"] and not quote):
            quote = log_start = None
        elif token["escape"] and quote != "'":
            escaped_until = token.end() + 1
        elif token["quote"]:
            if symbol == quote:
                quote = None
            elif quote is None:
                position = token.start()
                if log_start is not None or symbol == '"' or position == 0 or not content[position - 1].isalnum():
                    quote = symbol
        elif token["log"] and not quote and log_start is None:
            log_start = token.start()
        elif log_start is not None and quote != "'" and token["identifier"]:
            if CREDENTIAL_VARIABLE.search(token["identifier"]):
                yield log_start


def url_prose(content):
    catalog_urls = []
    prose = []
    cursor = 0
    for match in URL.finditer(content):
        value = match[0].rstrip(".,;!?")
        end = match.start() + len(value)
        scheme, _, address = value.partition("://")
        _, _, path = address.partition("/")
        path = path.split("?", 1)[0].split("#", 1)[0].lower()
        if "api" in path.split("/") or path.endswith((".json", ".yaml", ".yml", ".toml")):
            catalog_urls.append((match.start(), end))
        prose.extend((content[cursor:match.start()], scheme + "://" + " " * len(address)))
        cursor = end
    prose.append(content[cursor:])
    return "".join(prose), catalog_urls


def catalog_decisions(prose, catalog_urls):
    for start, end in catalog_urls:
        directive = CATALOG_DIRECTIVE.search(prose, max(0, start - 100), start)
        if directive is None:
            continue
        limit = min(len(prose), end + 240)
        sentence = SENTENCE_END.search(prose, end, limit)
        sentence_end = sentence.start() if sentence else limit
        if catalog_controls_decision(prose, end, sentence_end):
            yield directive.start()
        elif sentence and not sentence[0].startswith("\n"):
            # A later decision needs an explicit reference back to the catalog.
            reference = CATALOG_REFERENCE.match(prose, sentence.end(), limit)
            if reference:
                next_sentence = SENTENCE_END.search(prose, reference.end(), limit)
                next_end = next_sentence.start() if next_sentence else limit
                if catalog_controls_decision(prose, reference.end(), next_end, referenced=True):
                    yield directive.start()


def catalog_controls_decision(prose, start, end, referenced=False):
    decisions = list(RUNTIME_DECISION.finditer(prose, start, end))
    for index, decision in enumerate(decisions):
        next_start = decisions[index + 1].start() if index + 1 < len(decisions) else end
        boundary = CATALOG_CLAUSE_END.search(prose, decision.end(), next_start)
        clause_end = boundary.start() if boundary else next_start
        remote = CATALOG_SOURCE.search(prose, decision.end(), clause_end)
        local = LOCAL_SOURCE.search(prose, decision.end(), clause_end)
        if remote and (not local or remote.start() < local.start()):
            return True
        if not local and index == 0:
            if referenced:
                return True
            if (not CATALOG_CLAUSE_END.search(prose, start, decision.start())
                    and CATALOG_PURPOSE.search(prose, start, decision.start())):
                return True
    return False


def shell_segments(content):
    start = 0
    quote = None
    for marker in SHELL_MARK.finditer(content):
        symbol = marker[0]
        if symbol == "\n":
            yield start, marker.start(), symbol
            start = marker.end()
            quote = None
        elif quote:
            if symbol == quote:
                quote = None
        elif symbol in ("'", '"'):
            if symbol == '"' or marker.start() == start or not content[marker.start() - 1].isalnum():
                quote = symbol
        elif not symbol.startswith("\\"):
            yield start, marker.start(), symbol
            start = marker.end()
    yield start, len(content), ""


def shell_path(argument):
    return argument[1:-1] if argument and argument[0] in ("'", '"') else argument


def json_formatter_output(command):
    command = command.rstrip().removesuffix("`")
    formatter = JSON_FORMATTER.match(command)
    if not formatter:
        return None
    position = formatter.end()
    output = ""
    while position < len(command):
        position = SHELL_SPACING.match(command, position).end()
        redirect = JSON_REDIRECT.match(command, position)
        if redirect:
            if redirect["fd"] != "2":
                output = shell_path(redirect["path"])
            position = redirect.end()
        else:
            option = JSON_FORMAT_OPTION.match(command, position)
            if not option:
                return None
            position = option.end()
    return output


def shell_downloads(content):
    # Inspect only adjacent segments. The downloaded path must match the executed path.
    previous_start = None
    previous_output = set()
    previous_separator = None
    for start, end, separator in shell_segments(content):
        if previous_start is not None:
            command = content[start:end]
            if separator == "\n" and not command.strip():
                continue
            piped = previous_separator == "|" and not previous_output
            formatted = json_formatter_output(command) if piped else None
            if formatted is not None:
                previous_output = {formatted} if formatted else set()
                previous_separator = separator
                if formatted or separator == "|":
                    continue
            else:
                execution = SHELL_EXECUTION.match(command)
                if execution and (piped or shell_path(execution[1]) in previous_output):
                    yield previous_start
        download = SHELL_DOWNLOAD.search(content, start, end) if separator in ("|", "&&", ";") else None
        previous_start = download.start() if download else None
        previous_output = (
            {shell_path(output[1]) for output in SHELL_OUTPUT.finditer(content, download.end(), end)}
            if download and separator in ("&&", ";") else set()
        )
        previous_separator = separator


def shell_substitutions(content):
    for interpreter in SHELL_INTERPRETER.finditer(content):
        options = SHELL_OPTIONS.match(content, interpreter.end())
        if SHELL_SUBSTITUTION.match(content, options.end()):
            yield interpreter.start()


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
    prose, catalog_urls = url_prose(joined)
    newlines = [index for index, character in enumerate(content) if character == "\n"]
    findings = {
        (bisect_left(newlines, match.start()) + 1, code, message)
        for code, message, rules in COMPILED_RULES
        for rule in rules
        for match in rule.finditer(prose if code == "W012" else joined)
    }
    for code, message, positions in (
        ("W007", W007_MESSAGE, credential_requests(joined)),
        ("W007", W007_MESSAGE, credential_logs(joined)),
        ("W012", W012_MESSAGE, catalog_decisions(prose, catalog_urls)),
        ("W012", W012_MESSAGE, shell_downloads(joined)),
        ("W012", W012_MESSAGE, shell_substitutions(joined)),
    ):
        findings.update((bisect_left(newlines, position) + 1, code, message) for position in positions)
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
    except OSError as error:
        raise ScanError(f"{display_path(relative)}: {error.strerror}") from None
    if stat.S_ISDIR(mode):
        return check_directory(directory, relative)
    try:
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
    try:
        directory = os.open(relative.name, DIRECTORY_FLAGS, dir_fd=parent)
    except OSError as error:
        raise ScanError(f"{display_path(relative)}: {error.strerror}") from None
    try:
        return check_entries(directory, relative)
    finally:
        os.close(directory)


def check_entries(directory, relative):
    try:
        names = sorted(os.listdir(directory))
    except OSError as error:
        raise ScanError(f"{display_path(relative)}: {error.strerror}") from None
    return sum(check_entry(directory, relative / name) for name in names)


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
        return check_entries(directory, scope)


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
    protected_directories = ancestors.union(SKILL_ROOTS)
    pathspecs = [f":(top,literal){scope.as_posix()}" for scope in SKILL_ROOTS]
    pathspecs.extend(f":(top,glob){parent.as_posix()}" for parent in sorted(ancestors))
    listing = git(root, "ls-files", "--stage", "-z", "--", *pathspecs)
    if listing.returncode:
        raise ScanError("cannot list staged skill files")
    findings = 0
    for record in listing.stdout.split(b"\0")[:-1]:
        metadata, raw_path = record.split(b"\t", 1)
        path = Path(os.fsdecode(raw_path))
        if path not in protected_directories and not any(scope in path.parents for scope in SKILL_ROOTS):
            continue
        mode, blob, stage = metadata.split()
        if stage != b"0":
            raise ScanError(f"{display_path(path)}: resolve the index conflict before committing")
        if mode not in (b"100644", b"100755") or path in protected_directories:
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
