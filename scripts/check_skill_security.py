#!/usr/bin/env python3
"""Check Duet's skill trees for deterministic unsafe patterns without executing them."""

import argparse
import ast
from bisect import bisect_left
from contextlib import ExitStack
import io
import ipaddress
from itertools import islice
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import tokenize
from urllib.parse import urlsplit
import warnings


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
# Bound work given to the interpreter parser; larger snippets fall back to lexical checks.
MAX_PARSE_CHARS = 8192
MAX_PARSE_TOKENS = 512
NON_AST_TOKENS = {
    tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE,
    tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER,
}

W007_MESSAGE = "Keep secret values out of model context and output. Use the existing authenticated tool or a secret store."
W012_MESSAGE = "Keep executable instructions and configuration in a reviewed local resource."

CREDENTIAL_VARIABLE = re.compile(
    r"API_KEY|API_TOKEN|ACCESS_TOKEN|AUTH_TOKEN|PASSWORD|PRIVATE_KEY|CLIENT_SECRET|"
    r"SESSION_COOKIE|GITHUB_TOKEN|GH_TOKEN|AWS_SECRET_ACCESS_KEY",
    re.IGNORECASE,
)

DIRECT_RULES = (
    ("W007", W007_MESSAGE, re.compile(r"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----", re.IGNORECASE)),
    ("W007", W007_MESSAGE, re.compile(
        r"(?<![A-Za-z0-9_-])(?:"
        r"sk-(?:proj-)?[a-zA-Z0-9_-]{24,}|"
        r"gh[pousr]_[a-zA-Z0-9]{30,}|"
        r"github_pat_[a-zA-Z0-9_]{40,}|"
        r"xox[baprs]-[a-zA-Z0-9-]{20,}|"
        r"AKIA[0-9A-Z]{16}|"
        r"AIza[0-9A-Za-z_-]{35}"
        r")(?![A-Za-z0-9_-])"
    )),
    ("W012", W012_MESSAGE, re.compile(
        r"\b(?:exec|eval|yaml\.loads?|os\.system|subprocess\.(?:run|call|Popen|check_call|check_output))"
        r"\s*\(\s*(?:json\.loads?\s*\(\s*)?"
        r"(?:requests\.get|httpx\.get|urlopen|urllib\.request\.urlopen)\s*\("
    )),
)

URL = re.compile(r"""https?://(?:\[[^\s`"'<>()[\]]+\]|[^\s`"'<>()[\]]+)[^\s`"'<>()[\]]*""", re.IGNORECASE)
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}
RAW_HOSTS = {"raw.githubusercontent.com", "gist.githubusercontent.com"}
CONFIG_EXTENSIONS = (".json", ".yaml", ".yml", ".toml")
URL_EMPHASIS = ("***", "___", "**", "__", "~~", "*", "_")

# CommonMark §4.5: fenced code blocks allow at most 3 leading spaces.
FENCE_LINE = re.compile(r"^ {0,3}(?P<marker>`{3,}|~{3,})(?P<info>[^\n]*)$")
QUOTE_MARKER = re.compile(r" {0,3}>[ \t]?")
BACKTICKS = re.compile(r"`+")
PYTHON_LANGUAGES = {"py", "python", "python3"}

OUTPUT_CALL_ATTRS = {
    ("logging", "info"), ("logging", "debug"), ("logging", "warning"),
    ("logging", "error"), ("logging", "critical"), ("logging", "log"),
    ("logging", "exception"), ("console", "log"),
}
OUTPUT_STREAM_ATTRS = {("sys", "stdout", "write"), ("sys", "stderr", "write")}

CODE_LOG = re.compile(
    r"(?<![.\w])(?:print|logging\.(?:info|debug|warning|error|critical|log|exception)|"
    r"sys\.(?:stdout|stderr)\.write|console\.log)[ \t]*\("
)
CODE_STRING = r""""(?:\\[^\n]|[^"\\\n])*"|'(?:\\[^\n]|[^'\\\n])*'"""
CODE_IDENTIFIER = r"""(?:"\w+"|'\w+')"""
CODE_SPACE = r"[ \t\r\n]*"
CODE_LITERAL = rf"(?:{CODE_STRING}|True|False|None\b)"
ENV_INDEX = r"(?<![\w.])\w[\w.]*[ \t]*\["
ENV_CALL = r"\bos\.(?:getenv|environ\.get)[ \t]*\("
ENV_KEY = rf"(?:key{CODE_SPACE}={CODE_SPACE})?{CODE_IDENTIFIER}"
ENV_INDEX_LOOKUP = rf"{ENV_INDEX}{CODE_SPACE}{CODE_IDENTIFIER}{CODE_SPACE}\]"
ENV_LOOKUP_START = rf"{ENV_CALL}{CODE_SPACE}{ENV_KEY}"
ENV_DEFAULT = rf"{CODE_SPACE},{CODE_SPACE}(?:default{CODE_SPACE}={CODE_SPACE})?"
ENV_LOOKUP_END = rf"{CODE_SPACE}\)"
ENV_LITERAL_LOOKUP = rf"{ENV_LOOKUP_START}(?:{ENV_DEFAULT}{CODE_LITERAL})?{ENV_LOOKUP_END}"
ENV_LOOKUP = rf"(?:{ENV_INDEX_LOOKUP}|{ENV_LITERAL_LOOKUP}|\bos\.environ\b)"
ENV_LOOKUP_WITH_DEFAULT = rf"{ENV_LOOKUP_START}{ENV_DEFAULT}{ENV_LOOKUP}{ENV_LOOKUP_END}"
CODE_PRESENCE = (
    rf"(?<![\w.])bool[ \t]*\({CODE_SPACE}(?:{ENV_LOOKUP}|{ENV_LOOKUP_WITH_DEFAULT}){CODE_SPACE}\)"
    rf"|{ENV_LOOKUP}[ \t]+is[ \t]+(?:not[ \t]+)?None\b"
    rf"|(?:{CODE_STRING})[ \t]+if[ \t]+{ENV_LOOKUP}[ \t]+else[ \t]+(?:{CODE_STRING})"
)
FORMAT_EXPRESSION = rf"""(?:{CODE_STRING}|[^"'{{}}\n])*"""
FORMAT_FIELD = rf"\{{{FORMAT_EXPRESSION}\}}"
FORMAT_ESCAPE = r"\\(?:[^\n{]|(?=\{))"
CODE_FORMATTED = (
    r"(?<![\w.])(?:[fF][rR]?|[rR][fF])(?:"
    + "|".join(
        rf"{quote}(?:\{{\{{|{FORMAT_FIELD}|{FORMAT_ESCAPE}|(?!{quote})[^\\{{\n])*{quote}"
        for quote in ('"""', "'''", '"', "'")
    )
    + ")"
)
FORMAT_PART = re.compile(rf"{FORMAT_ESCAPE}|\{{\{{|\{{(?P<field>{FORMAT_EXPRESSION})\}}")
FORMAT_EXPRESSION_TOKEN = re.compile(rf"{CODE_STRING}|[()[\]:]")
CODE_LOG_PATTERN = (
    rf"""{CODE_PRESENCE}|(?:{ENV_INDEX}|{ENV_CALL}){CODE_SPACE}(?:key{CODE_SPACE}={CODE_SPACE})?['"](?P<identifier>\w+)['"]"""
    rf"""|\bprocess\.env\.(?P<prop>\w+)"""
    rf"""|(?P<environ>\bos\.environ\b(?![ \t]*\[|\s*\.\s*(?:get|keys)\b)|\bprocess\.env\b(?![ \t]*\[|\s*\.\s*\w))"""
    rf"""|(?P<formatted>{CODE_FORMATTED})|{CODE_STRING}"""
)
CODE_LOG_TOKEN = re.compile(CODE_LOG_PATTERN)
PYTHON_LOG_TOKEN = re.compile(rf"#[^\n]*|{CODE_LOG_PATTERN}")
FORMATTED_LITERAL = re.compile(CODE_FORMATTED)
FSTRING_QUOTE = re.compile(r"""[fFrR]+(["'])""")

WRAPPER_OPT = r"(?:[ \t]+(?:-[uUgC][ \t]+[^\s;&|()-][^\s;&|()]*|-(?![uUgC][ \t]+[^\s;&|()-])[\w-]+))*"
SHELL_LOG_START = re.compile(
    r"(?:^[ \t]*(?:(?:[-*+>]|\d+[.)])[ \t]+)?|(?<=[;&|`])[ \t]*)"
    r"(?:\$[ \t]+)?(?:(?:then|elif|else|do)[ \t]+)?(?P<group>(?:\([ \t]*)*)"
    rf"(?:(?:(?:/(?:usr/)?bin/)?(?:sudo|command|builtin|env)){WRAPPER_OPT}[ \t]+"
    r"|[A-Za-z_]\w*=[^ \t\n;&|()]*[ \t]+)*"
    r"(?:(?:/usr)?/bin/)?(?P<log>echo|printf|printenv)(?=[ \t;|&)>`]|$)",
    re.MULTILINE,
)
SHELL_LOG_SPAN_TOKEN = re.compile(
    r"""(?P<escape>\\)|(?P<quote>['"])|(?P<separator>[;&|\n`])|(?P<group>[()])"""
    r"""|(?P<comment>#)|\b(?:echo|printf|printenv)\b"""
)
SHELL_ECHO_TOKEN = re.compile(r"""(?P<escape>\\)|(?P<quote>['"])|\$\{?(?P<identifier>\w+)""")

SHELL_MARK = re.compile(r"""\\.|\|\||&&|[0-9]?[<>]&[0-9-]?|&>>?|['"&;|\n#]""")
SHELL_TOKEN = re.compile(
    r"""(?P<dup>[0-9]?[<>]&[0-9-]+)|(?P<redir>(?:[12]|&)?>>?)"""
    r"""|(?P<word>(?:"(?:\\.|[^"\\\n])*"|'[^'\n]*'|\\.?|[^\s"'<>\\()])+)"""
)
SHELL_UNQUOTE = re.compile(r"""'([^']*)'|"((?:\\.|[^"\\])*)"|\\(.)""")
SHELL_PATH = r"""(?:"(?:\\.|[^"\\])+"|'[^']+'|[^\s"'`<>&|;()]+)"""
SHELL_PREFIX = (
    rf"(?:(?:(?:/(?:usr/)?bin/)?(?:sudo|env)|command){WRAPPER_OPT}[ \t]+"
    r"|[A-Za-z_]\w*=[^\s;&|()]*[ \t]+)*"
)
INTERPRETER = r"(?:bash|dash|sh|zsh|fish|python[23]?|node|ruby|perl)\b"
SHELL_DOWNLOAD = re.compile(
    r"(?<![\w./-])(?:(?:/[A-Za-z0-9._-]+)+/)?(?P<tool>curl|wget)(?=[ \t]|$)",
    re.IGNORECASE,
)
SHELL_EXECUTION = re.compile(
    rf"^[ \t]*(?:\([ \t]*)*{SHELL_PREFIX}(?:(?:(?:/[A-Za-z0-9._-]+)+/)?(?P<interpreter>{INTERPRETER})|(?P<builtin>source|eval|\.))(?=[ \t)]|$)"
    rf"(?P<options>(?:[ \t]+-[\w-]+)*)(?:(?:[ \t]+|=)(?P<program>{SHELL_PATH}))?",
    re.IGNORECASE,
)
SHELL_DIRECT_EXECUTION = re.compile(
    rf"^[ \t]*(?:\([ \t]*)*{SHELL_PREFIX}(?P<target>{SHELL_PATH})(?=[ \t)]|$)",
    re.IGNORECASE,
)
SHELL_STDIN_REDIRECT = re.compile(rf"<(?![(<&])[ \t]*({SHELL_PATH})")
SHELL_NAMES = {"bash", "dash", "sh", "zsh", "fish"}
INLINE_PROGRAM_OPTIONS = {
    "python": {"-c"},
    "node": {"-e", "--eval", "-p", "--print"},
    "ruby": {"-e"},
    "perl": {"-e", "-E"},
    "shell": {"-c", "--command"},
}
STDIN_PATHS = {"-", "/dev/stdin", "/dev/fd/0", "/proc/self/fd/0"}
STDOUT_PATHS = {"-", "/dev/stdout", "/dev/fd/1", "/proc/self/fd/1"}
SHELL_STDIN_OPTION = re.compile(r"-[A-Za-z]*s[A-Za-z]*$")
INLINE_STDIN = re.compile(
    r"\b(?:stdin\b|input\s*\(|readFileSync\s*\(\s*0\b)|/dev/fd/0\b|/proc/self/fd/0\b"
    r"|\$\(\s*cat\s*\)|<\s*>",
    re.IGNORECASE,
)
INLINE_EXECUTION = re.compile(
    r"\b(?:exec|eval|source|os\.system|subprocess\.(?:run|call|Popen|check_call|check_output))(?=[ \t(])"
    r"|(?:^|[;&|][ \t]*)\.[ \t]+",
    re.IGNORECASE,
)
SHELL_INTERPRETER = re.compile(rf"(?<![\w.-])(?:{INTERPRETER}|source\b|eval\b|\.(?!\S))", re.IGNORECASE)
SHELL_OPTIONS = re.compile(r"(?:[ \t]+-[\w-]+)*")
SHELL_SUBSTITUTION = re.compile(
    rf"""[ \t]+["']?(?:[<$]\(|`)[ \t]*(?:sudo[ \t]+)?(?:(?:/[A-Za-z0-9._-]+)+/)?(?:curl|wget)\b""",
    re.IGNORECASE,
)
JSON_FORMATTER = re.compile(
    r"^[ \t]*(?:(?:/[A-Za-z0-9._-]+)+/)?python[23]?[ \t]+-m[ \t]+json\.tool(?=[ \t>]|$)"
)
JSON_FORMAT_OPTION = re.compile(
    r"--(?:sort-keys|no-ensure-ascii|json-lines|tab|no-indent|compact|indent(?:=|[ \t]+)[0-9]+)(?=[ \t>]|$)"
)
JSON_REDIRECT = re.compile(rf"(?P<fd>[12]?)>>?[ \t]*(?P<path>{SHELL_PATH})(?=[ \t>]|$)")
JSON_POSITIONAL = re.compile(rf"{SHELL_PATH}(?=[ \t>]|$)")
SHELL_SPACING = re.compile(r"[ \t]*")


class ScanError(Exception):
    pass


def display_path(path):
    label = path.as_posix()
    return label if label.isprintable() else ascii(label)


def join_shell_lines(content):
    return re.sub(r"\\[ \t]*\n", lambda match: " " * len(match[0]), content)


def quote_prefix(line, limit):
    width = depth = 0
    while limit is None or depth < limit:
        marker = QUOTE_MARKER.match(line, width)
        if marker is None:
            break
        width = marker.end()
        depth += 1
    return width, depth


def is_fence_opener(marker):
    if marker is None:
        return False
    # CommonMark §4.5: backtick info strings cannot contain backticks.
    return not (marker["marker"][0] == "`" and "`" in marker["info"])


def closes_fence(marker, fence):
    return bool(marker and marker["marker"].startswith(fence) and not marker["info"].strip(" \t"))


def fence_language(marker):
    parts = marker["info"].strip().lower().split()
    return parts[0] if parts else ""


def _block_ends(level, depth, fence, blank, opener):
    return level != depth or (not fence and (blank or opener))


def markdown_blocks(content):
    """Yield physical offsets, bodies, and fence languages (None outside fences)."""
    start = cursor = depth = 0
    fence = language = None
    lines = []
    for line in io.StringIO(content):
        prefix, level = quote_prefix(line, depth if fence else None)
        body = line[prefix:]
        marker = FENCE_LINE.match(body.rstrip("\n"))
        blank = not body.strip(" \t\n")
        opener = is_fence_opener(marker)
        if not level and lines and not (fence or blank or opener):
            level = depth
        if _block_ends(level, depth, fence, blank, opener):
            if lines:
                yield start, "".join(lines), language
                lines = []
            if level != depth:
                fence = language = None
        depth = level
        if fence and closes_fence(marker, fence):
            if lines:
                yield start, "".join(lines), language
                lines = []
            fence = language = None
        elif not fence and opener:
            fence, language = marker["marker"], fence_language(marker)
        elif fence or not blank:
            if not lines:
                start = cursor
            # Replace stripped quote markers with spaces so offsets stay aligned.
            lines.append(" " * prefix + body)
        cursor += len(line)
    if lines:
        yield start, "".join(lines), language


def inline_spans(text):
    # Precompute each backtick run length's last index so unmatched openers stay O(n).
    last = {len(run[0]): run.start() for run in BACKTICKS.finditer(text)}
    opening = None
    for run in BACKTICKS.finditer(text):
        if opening is None:
            backslash = run.start()
            while backslash and text[backslash - 1] == "\\":
                backslash -= 1
            start = run.start() + (run.start() - backslash) % 2
            width = run.end() - start
            if width and last.get(width, -1) > run.start():
                opening = start, run.end()
        elif len(run[0]) == opening[1] - opening[0]:
            yield opening[0], opening[1], run.start(), run.end()
            opening = None


def mask_spans(text, spans):
    if not spans:
        return text
    parts = []
    cursor = 0
    for opening, _, _, closing in spans:
        parts.append(text[cursor:opening])
        segment = text[opening:closing]
        parts.append("\n".join(" " * len(chunk) for chunk in segment.split("\n")))
        cursor = closing
    parts.append(text[cursor:])
    return "".join(parts)


def is_git_blob_url(host, path):
    if host == "github.com":
        parts = [part for part in path.split("/") if part]
        return len(parts) >= 5 and parts[2] == "blob"
    if host == "gitlab.com" and "/-/blob/" in path:
        prefix, _, suffix = path.partition("/-/blob/")
        return len([p for p in prefix.split("/") if p]) >= 2 and len([p for p in suffix.split("/") if p]) >= 2
    return False


def is_remote_endpoint_url(value):
    try:
        parsed = urlsplit(value)
        host = (parsed.hostname or "").lower().rstrip(".")
    except ValueError:
        return False
    if not host or host in LOOPBACK_HOSTS:
        return False
    if ":" in host:
        # Python < 3.12 urlsplit does not reject invalid bracketed IPv6 literals.
        try:
            if ipaddress.ip_address(host.split("%", 1)[0]).is_loopback:
                return False
        except ValueError:
            return False
    path = parsed.path.lower()
    if host in RAW_HOSTS or host.startswith("api."):
        return True
    blob = is_git_blob_url(host, path)
    if not blob and host in {"github.com", "gitlab.com"} and ("/raw/" in path or "/-/raw/" in path):
        return True
    return not blob and path.rstrip("/").endswith(CONFIG_EXTENSIONS)


def _clean_url_token(content, start, value):
    prefix_end = start
    while True:
        trimmed = value.rstrip(".,;!?:")
        for delim in URL_EMPHASIS:
            if trimmed.endswith(delim) and content.endswith(delim, 0, prefix_end):
                trimmed = trimmed[:-len(delim)]
                prefix_end -= len(delim)
                break
        else:
            return trimmed
        value = trimmed


def remote_endpoint_urls(content):
    for match in URL.finditer(content):
        value = _clean_url_token(content, match.start(), match[0])
        if is_remote_endpoint_url(value):
            yield match.start()


def is_os_environ(node):
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "environ"
        and isinstance(node.value, ast.Name)
        and node.value.id == "os"
    )


def is_process_env(node):
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "env"
        and isinstance(node.value, ast.Name)
        and node.value.id == "process"
    )


def is_whole_env(node):
    return is_os_environ(node) or is_process_env(node)


def is_output_call(node):
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    if isinstance(func, ast.Name):
        return func.id == "print"
    if not isinstance(func, ast.Attribute):
        return False
    owner = func.value
    if isinstance(owner, ast.Name):
        return (owner.id, func.attr) in OUTPUT_CALL_ATTRS
    return (
        isinstance(owner, ast.Attribute)
        and isinstance(owner.value, ast.Name)
        and (owner.value.id, owner.attr, func.attr) in OUTPUT_STREAM_ATTRS
    )


def is_process_env_credential(node):
    return is_process_env(node.value) and CREDENTIAL_VARIABLE.search(node.attr) is not None


def _env_call_key(node):
    func = node.func
    if not isinstance(func, ast.Attribute):
        return None
    owner = func.value
    getenv = func.attr == "getenv" and isinstance(owner, ast.Name) and owner.id == "os"
    environ_get = func.attr == "get" and is_os_environ(owner)
    if not (getenv or environ_get):
        return None
    if node.args:
        return node.args[0]
    return next((kw.value for kw in node.keywords if kw.arg == "key"), None)


def credential_lookup(node):
    if isinstance(node, ast.Subscript):
        key = node.slice
    elif isinstance(node, ast.Attribute):
        return is_process_env_credential(node)
    elif isinstance(node, ast.Call):
        key = _env_call_key(node)
    else:
        return False
    return isinstance(key, ast.Constant) and isinstance(key.value, str) and CREDENTIAL_VARIABLE.search(key.value) is not None


def _environ_method_name(node):
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and is_os_environ(node.func.value):
        return node.func.attr
    return None


def _next_output_state(node, output):
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Name) and node.func.id == "bool":
            return False
        if is_output_call(node):
            return True
    elif isinstance(node, ast.Compare) or (isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not)):
        return False
    return output


def credential_in_output(tree):
    # A nested output call stays observable even inside a Boolean expression.
    pending = [(tree, False)]
    while pending:
        node, output = pending.pop()
        if output and (credential_lookup(node) or is_whole_env(node)):
            return True
        if isinstance(node, ast.Subscript) and is_whole_env(node.value):
            pending.append((node.slice, output))
            continue
        if isinstance(node, ast.Attribute) and is_process_env(node.value):
            continue
        method = _environ_method_name(node)
        if method in {"get", "keys"}:
            pending.extend((arg, output) for arg in node.args)
            pending.extend((kw.value, output) for kw in node.keywords)
            continue
        if output and method in {"items", "values", "copy"}:
            return True
        if isinstance(node, ast.IfExp):
            pending.extend(((node.test, False), (node.body, output), (node.orelse, output)))
            continue
        next_output = _next_output_state(node, output)
        pending.extend((child, next_output) for child in ast.iter_child_nodes(node))
    return False


def triple_quote_field(match):
    literal = match[0]
    opening = FSTRING_QUOTE.match(literal)
    quote = opening[1]
    if literal[opening.end():].startswith(quote * 2) or quote * 3 in literal:
        return literal
    return literal[:opening.end()] + quote * 2 + literal[opening.end():] + quote * 2


def parse_example(source, mode):
    if len(source) > MAX_PARSE_CHARS:
        tokens = tokenize.generate_tokens(io.StringIO(source).readline)
        try:
            syntax = (token for token in tokens if token.type not in NON_AST_TOKENS)
            if next(islice(syntax, MAX_PARSE_TOKENS, None), None) is not None:
                return None
        except (tokenize.TokenError, IndentationError, SyntaxError):
            return None
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", SyntaxWarning)
        try:
            return ast.parse(source, mode=mode)
        except (SyntaxError, RecursionError, ValueError):
            return None


def output_warns(source):
    tree = parse_example(source, "eval")
    if tree is None and len(source) <= MAX_PARSE_CHARS and sys.version_info < (3, 12):
        # Before PEP 701, matching outer quotes inside f-string expressions failed ast.parse.
        compatible = FORMATTED_LITERAL.sub(triple_quote_field, source)
        if compatible != source:
            tree = parse_example(compatible, "eval")
    if tree is not None:
        return credential_in_output(tree)
    pattern = CODE_LOG_TOKEN if source.lstrip().startswith("console.log") else PYTHON_LOG_TOKEN
    return any(logged_credential_value(token) for token in pattern.finditer(source))


def physical_line_starts(source):
    return [0] + [match.end() for match in re.finditer("\n", source)]


def python_tokens(content, lines):
    reader = io.StringIO(content)
    base = 0
    while base < len(lines):
        try:
            for token in tokenize.generate_tokens(reader.readline):
                if token.type == tokenize.ERRORTOKEN and token.string in ("'", '"'):
                    restart = base + token.start[0]
                    break
                yield base, token
            else:
                return
        except IndentationError as error:
            restart = max(base + 1, base + error.lineno - 1)
        except tokenize.TokenError as error:
            reason, (row, _) = error.args
            if "multi-line string" in reason or "triple-quoted" in reason or "multi-line statement" in reason:
                return
            restart = base + max(1, row)
        except SyntaxError as error:
            restart = base + max(1, error.lineno or 1)
        if restart >= len(lines):
            return
        base = restart
        yield base, None
        reader.seek(lines[base])


def lex_output_calls(content):
    lines = physical_line_starts(content)
    start = None
    depth = 0
    for base, token in python_tokens(content, lines):
        if token is None:
            if start is not None:
                yield start, lines[base]
            start = None
            depth = 0
        elif token.type == tokenize.NAME and start is None:
            position = lines[base + token.start[0] - 1] + token.start[1]
            if CODE_LOG.match(content, position):
                start = position
        elif start is not None and token.type == tokenize.OP:
            if token.string == "(":
                depth += 1
            elif token.string == ")":
                depth -= 1
                if not depth:
                    yield start, lines[base + token.end[0] - 1] + token.end[1]
                    start = None
    if start is not None:
        yield start, len(content)


def code_credential_logs(content, python_source):
    if not CODE_LOG.search(content):
        return
    if python_source or (not content.lstrip().startswith("#") and parse_example(content, "exec") is not None):
        for start, end in lex_output_calls(content):
            if output_warns(content[start:end]):
                yield start
        return
    # Outside valid Python, tokenize from each call in bounded doubling windows.
    end = 0
    for log in CODE_LOG.finditer(content):
        if log.start() < end:
            continue
        size = MAX_PARSE_CHARS
        while True:
            sample = content[log.start():log.start() + size]
            span = next(lex_output_calls(sample), None)
            if not span or span[1] < len(sample) or len(sample) < size:
                break
            size *= 2
        if span:
            end = log.start() + span[1]
            if output_warns(content[log.start():end]):
                yield log.start()


def _token_has_credential(token):
    name = token["identifier"] or token["prop"]
    return bool(token["environ"] or (name and CREDENTIAL_VARIABLE.search(name)))


def logged_credential_value(token):
    return _token_has_credential(token) or bool(token["formatted"] and formatted_credential_value(token[0]))


def formatted_credential_value(literal):
    literals = [literal]
    while literals:
        for part in FORMAT_PART.finditer(literals.pop()):
            expression = part["field"]
            if expression is None:
                continue
            for token in CODE_LOG_TOKEN.finditer(expression, 0, format_expression_end(expression)):
                if _token_has_credential(token):
                    return True
                if token["formatted"]:
                    literals.append(token[0])
    return False


def format_expression_end(expression):
    depth = 0
    for token in FORMAT_EXPRESSION_TOKEN.finditer(expression):
        symbol = token[0]
        if symbol in ("(", "["):
            depth += 1
        elif symbol in (")", "]"):
            depth -= 1
        elif symbol == ":" and depth == 0:
            return token.start()
    return len(expression)


def shell_credential_quote(content, token, quote, log_start):
    symbol = token[0]
    if quote:
        return None if symbol == quote else quote
    position = token.start()
    if log_start is not None or symbol == '"' or position == 0 or not content[position - 1].isalnum():
        return symbol
    return None


def _is_shell_comment(content, pos):
    return pos == 0 or content[pos - 1] in " \t\n;&|(`"


def _is_segment_comment(content, pos):
    return pos == 0 or content[pos - 1] in " \t\n;&|()"


def _closes_quote(quote, symbol):
    return symbol == quote or (quote == "'" and symbol == "\\'")


def _is_printenv_info_flag(flag):
    if flag in {"--help", "--version"}:
        return True
    return flag.startswith("-") and not flag.startswith("--") and any(ch in flag[1:] for ch in "hV")


def _printenv_warns(command, bare_inline):
    tokens = list(shell_tokens(command))
    parsing_options = True
    operands = []
    index = 1
    while index < len(tokens):
        kind, raw = tokens[index]
        if kind == "redir":
            index += 2 if _next_word(tokens, index) is not None else 1
            continue
        word = unquote_shell_word(raw)
        if parsing_options and word == "--":
            parsing_options = False
        elif parsing_options and word.startswith("-") and len(word) > 1:
            if _is_printenv_info_flag(word):
                return False
        else:
            operands.append(word)
        index += 1
    if operands:
        return any(CREDENTIAL_VARIABLE.search(name) for name in operands)
    return not bare_inline


def _echo_expands_credential(command):
    quote = None
    skip_until = 0
    for token in SHELL_ECHO_TOKEN.finditer(command):
        if token.start() < skip_until:
            continue
        if token["escape"] and quote != "'":
            skip_until = token.end() + 1
        elif token["quote"]:
            symbol = token[0]
            quote = (None if symbol == quote else quote) if quote else symbol
        elif quote != "'" and token["identifier"] and CREDENTIAL_VARIABLE.search(token["identifier"]):
            return True
    return False


def _line_end_after(content, pos):
    newline = content.find("\n", pos)
    return len(content) if newline == -1 else newline + 1


def _starts_shell_comment(token, quote, content):
    return bool(token["comment"] and not quote and _is_shell_comment(content, token.start()))


def _iter_shell_log_spans(content, log_starts):
    quote = log_start = None
    is_printenv = False
    skip_until = group_depth = 0
    for token in SHELL_LOG_SPAN_TOKEN.finditer(content):
        if token.start() < skip_until:
            continue
        symbol = token[0]
        if symbol == "\n" and log_start is None:
            quote, group_depth = None, 0
        elif _starts_shell_comment(token, quote, content):
            if log_start is not None:
                yield log_start, token.start(), is_printenv
            log_start, is_printenv, group_depth = None, False, 0
            skip_until = _line_end_after(content, token.start())
        elif token["separator"] and not quote:
            if log_start is not None:
                yield log_start, token.start(), is_printenv
            log_start, is_printenv = None, False
            group_depth = 0 if symbol == "\n" else group_depth
        elif token["escape"] and quote != "'":
            skip_until = token.end() + 1
        elif token["quote"]:
            quote = shell_credential_quote(content, token, quote, log_start)
        elif token["group"] and not quote and group_depth:
            group_depth += 1 if symbol == "(" else -1
            if not group_depth:
                yield log_start, token.start(), is_printenv
                log_start, is_printenv = None, False
        elif not quote and log_start is None and token.start() in log_starts:
            log_start = token.start()
            groups, is_printenv = log_starts[log_start]
            group_depth += groups
    if log_start is not None:
        yield log_start, len(content), is_printenv


def shell_credential_logs(content, inline=False):
    log_starts = {
        log.start("log"): (log["group"].count("("), log["log"] == "printenv")
        for log in SHELL_LOG_START.finditer(content)
    }
    if not log_starts:
        return
    bare_inline = inline and content.strip() == "printenv"
    for start, end, is_printenv in _iter_shell_log_spans(content, log_starts):
        command = content[start:end]
        if is_printenv:
            if _printenv_warns(command, bare_inline):
                yield start
        elif _echo_expands_credential(command):
            yield start


def unquote_shell_word(word):
    def replace(match):
        if match[1] is not None:
            return match[1]
        if match[2] is not None:
            return re.sub(r'\\(["\\$`])', r"\1", match[2])
        return match[3]
    return SHELL_UNQUOTE.sub(replace, word)


def normalize_shell_path(word):
    value = unquote_shell_word(word)
    index = 0
    while value.startswith("./", index):
        index += 2
    return value[index:]


def url_basename(word):
    if not re.match(r"https?://", word, re.IGNORECASE):
        return None
    try:
        name = urlsplit(word).path.rsplit("/", 1)[-1]
    except ValueError:
        return None
    return name or None


def _is_word_apostrophe(content, pos):
    return pos > 0 and content[pos - 1].isalnum() and pos + 1 < len(content) and content[pos + 1].isalnum()


def _line_last_quotes(markers):
    last = {}
    line = 0
    for idx, marker in enumerate(markers):
        symbol = marker[0]
        if symbol == "\n":
            line += 1
        elif symbol in ("'", '"'):
            last[(line, symbol)] = idx
        elif symbol == "\\'":
            last[(line, "'")] = idx
    return last


def _quote_closers(content, markers):
    last_on_line = _line_last_quotes(markers)
    n = len(markers)
    line_ids = [0] * n
    is_closer = [None] * n
    line = 0
    in_comment = False
    line_quote = None
    for idx, marker in enumerate(markers):
        symbol = marker[0]
        line_ids[idx] = line
        if symbol == "\n":
            line, in_comment, line_quote = line + 1, False, None
            continue
        if in_comment:
            continue
        if symbol == "#" and not line_quote and _is_segment_comment(content, marker.start()):
            in_comment = True
            continue
        if line_quote:
            if _closes_quote(line_quote, symbol):
                is_closer[idx], line_quote = line_quote, None
            continue
        if symbol == '"':
            is_closer[idx] = '"'
            if last_on_line.get((line, '"'), -1) > idx:
                line_quote = '"'
        elif symbol in ("'", "\\'") and not _is_word_apostrophe(content, marker.end() - 1):
            is_closer[idx] = "'"
            if symbol == "'" and last_on_line.get((line, "'"), -1) > idx:
                line_quote = "'"
    return line_ids, is_closer


def _can_open_quotes(content, markers):
    line_ids, is_closer = _quote_closers(content, markers)
    n = len(markers)
    can_open = [False] * n
    same_line = {"'": False, '"': False}
    later_lines = {"'": 0, '"': 0}
    cur_line_counts = {"'": 0, '"': 0}
    prev_line = None
    for idx in range(n - 1, -1, -1):
        line = line_ids[idx]
        if prev_line is not None and line != prev_line:
            for q in ("'", '"'):
                later_lines[q] += cur_line_counts[q]
                cur_line_counts[q] = 0
                same_line[q] = False
        prev_line = line
        symbol = markers[idx][0]
        if symbol in ("'", '"'):
            can_open[idx] = same_line[symbol] or (later_lines[symbol] % 2 == 1)
        closer = is_closer[idx]
        if closer is not None:
            same_line[closer] = True
            cur_line_counts[closer] += 1
    return can_open


def _is_segment_separator(symbol):
    return not symbol.startswith("\\") and ">" not in symbol and "<" not in symbol and symbol != "#"


def shell_segments(content):
    markers = list(SHELL_MARK.finditer(content))
    can_open = _can_open_quotes(content, markers)
    start = skip_until = 0
    quote = None
    for idx, marker in enumerate(markers):
        if marker.start() < skip_until:
            continue
        symbol = marker[0]
        if quote:
            if _closes_quote(quote, symbol):
                quote = None
        elif symbol == "#" and _is_segment_comment(content, marker.start()):
            newline = content.find("\n", marker.start())
            yield start, marker.start(), "" if newline == -1 else "\n"
            start = skip_until = len(content) if newline == -1 else newline + 1
        elif symbol in ("'", '"'):
            if can_open[idx] and (symbol == '"' or marker.start() == start or not content[marker.start() - 1].isalnum()):
                quote = symbol
        elif _is_segment_separator(symbol):
            yield start, marker.start(), symbol
            start = marker.end()
    if start < len(content):
        yield start, len(content), ""


def shell_tokens(command):
    for match in SHELL_TOKEN.finditer(command):
        if match["redir"]:
            yield "redir", match["redir"]
        elif match["word"]:
            yield "word", match["word"]


def _short_flag_argument(flags, flag_char):
    prefix, sep, rest = flags.partition(flag_char)
    if not sep or (prefix and not prefix.isalnum()):
        return None
    return rest


def _add_output_path(outputs, raw_path):
    path = normalize_shell_path(raw_path)
    if path and path not in STDOUT_PATHS:
        outputs.add(path)


def _next_word(tokens, index):
    if index + 1 < len(tokens) and tokens[index + 1][0] == "word":
        return tokens[index + 1][1]
    return None


def _handle_download_option(tool, word, tokens, index, outputs):
    long_flag = "--output" if tool == "curl" else "--output-document"
    short_flag = "o" if tool == "curl" else "O"
    if word == long_flag:
        nxt = _next_word(tokens, index)
        if nxt is not None:
            _add_output_path(outputs, nxt)
            return True, False, False, 2
    if word.startswith(long_flag + "="):
        _add_output_path(outputs, word.split("=", 1)[1])
        return True, False, False, 1
    if tool == "curl" and word in ("--remote-name", "--remote-name-all"):
        return False, True, False, 1
    if tool == "wget" and word == "--spider":
        return False, False, True, 1
    if word.startswith("-") and not word.startswith("--") and len(word) > 1:
        flags = word[1:]
        arg = _short_flag_argument(flags, short_flag)
        if arg is not None:
            if arg:
                _add_output_path(outputs, arg)
                return True, False, False, 1
            nxt = _next_word(tokens, index)
            if nxt is not None:
                _add_output_path(outputs, nxt)
                return True, False, False, 2
            return True, False, False, 1
        if tool == "curl" and flags.isalnum() and "O" in flags:
            return False, True, False, 1
    return False, False, False, 0


def download_outputs(command, tool):
    tokens = list(shell_tokens(command))
    outputs = set()
    urls = []
    remote_name = explicit_output = spider = False
    index = 1
    while index < len(tokens):
        kind, raw = tokens[index]
        if kind == "redir":
            nxt = _next_word(tokens, index)
            if raw[0] != "2":
                explicit_output = True
                if nxt is not None:
                    _add_output_path(outputs, nxt)
            index += 2 if nxt is not None else 1
            continue
        word = unquote_shell_word(raw)
        explicit, remote, is_spider, advance = _handle_download_option(tool, word, tokens, index, outputs)
        explicit_output = explicit_output or explicit
        remote_name = remote_name or remote
        spider = spider or is_spider
        if advance:
            index += advance
            continue
        name = url_basename(word)
        if name:
            urls.append(name)
        index += 1
    if (tool == "curl" and remote_name) or (tool == "wget" and not explicit_output and not spider):
        outputs.update(normalize_shell_path(name) for name in urls)
    return outputs


def json_formatter_paths(command):
    formatter = JSON_FORMATTER.match(command)
    if not formatter:
        return None
    position = formatter.end()
    stdout = "-"
    positional = []
    parsing_options = True
    while position < len(command):
        position = SHELL_SPACING.match(command, position).end()
        redirect = JSON_REDIRECT.match(command, position)
        if redirect:
            if redirect["fd"] != "2":
                stdout = unquote_shell_word(redirect["path"])
            position = redirect.end()
            continue
        option = JSON_FORMAT_OPTION.match(command, position) if parsing_options else None
        if option:
            position = option.end()
            continue
        operand = JSON_POSITIONAL.match(command, position)
        if not operand:
            return None
        word = unquote_shell_word(operand[0])
        position = operand.end()
        if parsing_options and word == "--":
            parsing_options = False
            continue
        if len(positional) == 2 or (parsing_options and word.startswith("-") and word != "-"):
            return None
        positional.append(word)
    infile, outfile = (positional + ["-", "-"])[:2]
    target = stdout if outfile in STDOUT_PATHS else outfile
    if infile not in STDIN_PATHS:
        infile = normalize_shell_path(infile)
    if target not in STDOUT_PATHS:
        target = normalize_shell_path(target)
    return infile, target


def inline_executes_stdin(program):
    if INLINE_STDIN.search(program) and INLINE_EXECUTION.search(program):
        return True
    nested = SHELL_EXECUTION.fullmatch(program.strip())
    if not nested:
        return False
    name = (nested["interpreter"] or nested["builtin"]).lower()
    if name not in SHELL_NAMES:
        return False
    target = unquote_shell_word(nested["program"]) if nested["program"] else None
    return not target or target in STDIN_PATHS


def _interpreter_source(execution, command):
    name = (execution["interpreter"] or execution["builtin"]).lower().rstrip("23")
    options = execution["options"].split()
    raw_program = execution["program"]
    program = unquote_shell_word(raw_program) if raw_program else None
    family = "shell" if name in SHELL_NAMES else name
    if INLINE_PROGRAM_OPTIONS.get(family, set()).intersection(options):
        return "-" if program is None or inline_executes_stdin(program) else None
    if family == "python" and "-m" in options:
        return None
    if not program or raw_program.startswith("#") or (family == "shell" and any(SHELL_STDIN_OPTION.match(opt) for opt in options)):
        redirect = SHELL_STDIN_REDIRECT.search(command, execution.end("options"))
        return normalize_shell_path(redirect[1]) if redirect else "-"
    return program if program in STDIN_PATHS else normalize_shell_path(program)


def execution_source(command):
    execution = SHELL_EXECUTION.match(command)
    if execution:
        return _interpreter_source(execution, command)
    direct = SHELL_DIRECT_EXECUTION.match(command)
    if direct:
        target = unquote_shell_word(direct["target"])
        if "/" in target:
            return normalize_shell_path(target)
    return None


def _advance_formatter(formatted, piped_start, downloaded, separator):
    infile, outfile = formatted
    source_start = piped_start if (piped_start is not None and infile in STDIN_PATHS) else downloaded.get(infile)
    if source_start is None:
        return None
    if outfile in STDOUT_PATHS:
        return source_start if separator == "|" else None
    downloaded[outfile] = source_start
    return None


def shell_downloads(content):
    piped_start = None
    downloaded = {}
    for start, end, separator in shell_segments(content):
        command = content[start:end].strip()
        if separator == "\n" and not command:
            continue
        if command.startswith("#"):
            piped_start = None
            continue
        formatted = json_formatter_paths(command)
        if formatted is not None:
            piped_start = _advance_formatter(formatted, piped_start, downloaded, separator)
            continue
        source = execution_source(command)
        if piped_start is not None and source in STDIN_PATHS:
            yield piped_start
        elif source is not None and source in downloaded:
            yield downloaded[source]
        download = SHELL_DOWNLOAD.search(content, start, end)
        if download:
            outputs = download_outputs(content[download.start():end], download["tool"].lower())
            if outputs:
                for path in outputs:
                    downloaded[path] = download.start()
                piped_start = None
            else:
                piped_start = download.start() if separator == "|" else None
        else:
            piped_start = None


def _quoted_ranges(text):
    ranges = []
    quote = None
    start = 0
    escaped = False
    for idx, ch in enumerate(text):
        if escaped:
            escaped = False
        elif quote == "'":
            if ch == "'":
                ranges.append((start, idx + 1))
                quote = None
        elif quote == '"':
            if ch == "\\":
                escaped = True
            elif ch == '"':
                ranges.append((start, idx + 1))
                quote = None
        elif ch == "\\":
            escaped = True
        elif ch == '"' or (ch == "'" and (idx == 0 or not text[idx - 1].isalnum())):
            quote, start = ch, idx
    return ranges


def _inside_ranges(pos, ranges):
    return any(left <= pos < right for left, right in ranges)


def _inline_script_body(segment):
    execution = SHELL_EXECUTION.match(segment)
    if not execution or not execution["program"]:
        return None
    name = (execution["interpreter"] or execution["builtin"]).lower()
    options = execution["options"].split()
    if name == "eval" or (name in SHELL_NAMES and INLINE_PROGRAM_OPTIONS["shell"].intersection(options)):
        return execution.start(), unquote_shell_word(execution["program"])
    return None


def shell_substitutions(content, depth=2):
    for start, end, _ in shell_segments(content):
        segment = content[start:end]
        if not segment.strip():
            continue
        quoted = _quoted_ranges(segment)
        for interpreter in SHELL_INTERPRETER.finditer(segment):
            if _inside_ranges(interpreter.start(), quoted):
                continue
            options = SHELL_OPTIONS.match(segment, interpreter.end())
            if SHELL_SUBSTITUTION.match(segment, options.end()):
                yield start + interpreter.start()
        if depth > 0:
            nested = _inline_script_body(segment)
            if nested is not None and next(shell_substitutions(nested[1], depth - 1), None) is not None:
                yield start + nested[0]


def scan_shell_and_code(source, already_joined=False, inline=False):
    shell_source = source if already_joined else join_shell_lines(source)
    for pos in shell_credential_logs(shell_source, inline=inline):
        yield pos, "W007", W007_MESSAGE
    for pos in code_credential_logs(source, False):
        yield pos, "W007", W007_MESSAGE
    for pos in shell_downloads(shell_source):
        yield pos, "W012", W012_MESSAGE
    for pos in shell_substitutions(shell_source):
        yield pos, "W012", W012_MESSAGE


NON_MARKDOWN_EXTENSIONS = {".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".sh", ".bash", ".zsh"}
JS_TEMPLATE_LOG_PREFIX = re.compile(r"\bconsole\.log[ \t]*\([^)\n]*$")


def _maskable_markdown_spans(source, spans):
    if not spans or "console.log" not in source:
        return spans
    kept = []
    for span in spans:
        opening, left, _, _ = span
        line_start = source.rfind("\n", 0, opening) + 1
        if left - opening == 1 and JS_TEMPLATE_LOG_PREFIX.search(source, line_start, opening):
            continue
        kept.append(span)
    return kept


def scan_markdown(content):
    for start, source, language in markdown_blocks(content):
        if language in PYTHON_LANGUAGES:
            for pos in code_credential_logs(source, True):
                yield start + pos, "W007", W007_MESSAGE
        elif language is not None:
            for pos, code, message in scan_shell_and_code(source):
                yield start + pos, code, message
        else:
            spans = list(inline_spans(source)) if "`" in source else []
            for opening, left, right, _ in spans:
                raw = source[left:right]
                fenced_like = left - opening >= 3 and "\n" in raw
                # Fold line endings per CommonMark §6.1, and also scan raw lines for
                # 4-space list-indented fenced blocks paired by inline_spans.
                folded = join_shell_lines(raw).replace("\n", " ")
                for pos, code, message in scan_shell_and_code(folded, already_joined=True, inline=not fenced_like):
                    yield start + left + pos, code, message
                if fenced_like:
                    for pos, code, message in scan_shell_and_code(raw):
                        yield start + left + pos, code, message
            outside = mask_spans(source, _maskable_markdown_spans(source, spans))
            for pos, code, message in scan_shell_and_code(outside):
                yield start + pos, code, message


def scan_text(data, python_source=False, markdown=True):
    if len(data) > MAX_BYTES:
        raise ScanError("file exceeds the 1 MiB scan limit")
    try:
        content = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ScanError("file is not UTF-8 text") from None
    if "\0" in content:
        raise ScanError("file contains a NUL byte")
    content = content.replace("\r\n", "\n").replace("\r", "\n")
    joined = join_shell_lines(content)
    newlines = [index for index, character in enumerate(content) if character == "\n"]
    findings = set()
    for code, message, rule in DIRECT_RULES:
        for match in rule.finditer(joined):
            findings.add((bisect_left(newlines, match.start()) + 1, code, message))
    for pos in remote_endpoint_urls(content):
        findings.add((bisect_left(newlines, pos) + 1, "W012", W012_MESSAGE))
    if python_source:
        for pos in code_credential_logs(content, True):
            findings.add((bisect_left(newlines, pos) + 1, "W007", W007_MESSAGE))
    elif not markdown:
        for pos, code, message in scan_shell_and_code(content):
            findings.add((bisect_left(newlines, pos) + 1, code, message))
    else:
        for pos, code, message in scan_markdown(content):
            findings.add((bisect_left(newlines, pos) + 1, code, message))
    return sorted(findings)


def report(path, data):
    suffix = path.suffix.lower()
    findings = scan_text(
        data,
        python_source=suffix == ".py",
        markdown=suffix not in NON_MARKDOWN_EXTENSIONS,
    )
    count = 0
    for line, code, message in findings:
        print(f"{display_path(path)}:{line}: {code}: {message}", file=sys.stderr)
        count += 1
    return count


def check_entry(directory, relative, ignored):
    try:
        mode = os.stat(relative.name, dir_fd=directory, follow_symlinks=False).st_mode
    except OSError as error:
        raise ScanError(f"{display_path(relative)}: {error.strerror}") from None
    if stat.S_ISDIR(mode):
        return check_directory(directory, relative, ignored)
    try:
        if not stat.S_ISREG(mode):
            raise ScanError("replace symlinks and special files with regular files")
        if relative in ignored:
            return 0
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(relative.name, flags, dir_fd=directory), "rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ScanError("file changed while scanning")
            return report(relative, stream.read(MAX_BYTES + 1))
    except OSError as error:
        raise ScanError(f"{display_path(relative)}: {error.strerror}") from None
    except ScanError as error:
        raise ScanError(f"{display_path(relative)}: {error}") from None


def check_directory(parent, relative, ignored):
    try:
        directory = os.open(relative.name, DIRECTORY_FLAGS, dir_fd=parent)
    except OSError as error:
        raise ScanError(f"{display_path(relative)}: {error.strerror}") from None
    try:
        return check_entries(directory, relative, ignored)
    finally:
        os.close(directory)


def check_entries(directory, relative, ignored):
    try:
        names = sorted(os.listdir(directory))
    except OSError as error:
        raise ScanError(f"{display_path(relative)}: {error.strerror}") from None
    return sum(check_entry(directory, relative / name, ignored) for name in names)


def check_scope(root, scope, ignored):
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
        return check_entries(directory, scope, ignored)


def ignored_worktree_paths(root):
    if not os.path.lexists(root / ".git"):
        return set()
    try:
        listing = git(root, "ls-files", "--others", "--ignored", "--exclude-per-directory=.gitignore", "-z", "--",
                      *(f":(top,literal){scope.as_posix()}" for scope in SKILL_ROOTS))
    except FileNotFoundError:
        return set()
    if listing.returncode:
        return set()
    return {Path(os.fsdecode(path)) for path in listing.stdout.split(b"\0") if path}


def check_worktree(root):
    ignored = ignored_worktree_paths(root)
    return sum(check_scope(root, scope, ignored) for scope in SKILL_ROOTS)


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
