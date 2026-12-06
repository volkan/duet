#!/usr/bin/env python3
"""Check Duet's skill trees for specific unsafe patterns without executing them."""

import argparse
import ast
from bisect import bisect_left, bisect_right
from contextlib import ExitStack
import io
from itertools import islice
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import tokenize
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

DIRECTIVE = r"(?:^[ \t]*(?:(?:[-*+>]|\d+[.)])[ \t]+)?|(?<=[.!?])[*_]{0,3}[ \t]+)[*_]{0,3}"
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
    rf"(?:{CREDENTIAL_VERB}"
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
    r"""(?P<escape>\\)|(?P<quote>['"])|(?P<separator>[;&|\n`])|(?P<group>[()])|\b(?:echo|printf)\b"""
    r"""|\$\{?(?P<identifier>\w+)""",
    re.IGNORECASE,
)
SHELL_LOG_START = re.compile(
    r"(?:^[ \t]*(?:(?:[-*+>]|\d+[.)])[ \t]+)?|(?<=[;&|`])[ \t]*)"
    r"(?:\$[ \t]+)?(?:(?:then|elif|else|do)[ \t]+)?(?P<group>(?:\([ \t]*)*)"
    r"(?:(?:sudo|command|builtin|env)(?:[ \t]+-[\w-]+)*[ \t]+"
    r"|[a-z_]\w*=[^ \t\n]*[ \t]+)*"
    r"(?P<log>echo|printf)(?=[ \t]|$)",
    re.IGNORECASE | re.MULTILINE,
)
PROHIBITED_EXECUTION = (
    r"\b(?:(?:never|do[ \t]+not|must[ \t]+not|don['’]t)[ \t]+(?:run|execute|use|invoke|type)"
    r"|avoid[ \t]+(?:running|executing|using|invoking|typing))[ \t]+"
)
PROHIBITED_SHELL_EXAMPLE = re.compile(
    rf"{PROHIBITED_EXECUTION}(?:(?:the[ \t]+)?(?:following[ \t]+)?(?:shell[ \t]+)?"
    rf"command(?:[ \t]*:[ \t]*|[ \t]+))?(?=`)",
    re.IGNORECASE,
)
PROHIBITED_PYTHON_EXAMPLE = re.compile(
    rf"{PROHIBITED_EXECUTION}(?:(?:the[ \t]+)?(?:following[ \t]+)?(?:Python[ \t]+)?"
    rf"(?:command|call|example)(?:[ \t]*:[ \t]*|[ \t]+))?(?=`)",
    re.IGNORECASE,
)
ENV_INDEX = r"(?<![\w.])\w[\w.]*[ \t]*\["
ENV_CALL = r"\bos\.(?:getenv|environ\.get)[ \t]*\("
PYTHON_LOG_CALL = r"\b(?:print|logging\.(?:info|debug))\("
CODE_LOG_CALL = rf"{PYTHON_LOG_CALL}|\bconsole\.log\("
CODE_LOG = re.compile(CODE_LOG_CALL, re.IGNORECASE)
PYTHON_LOG = re.compile(PYTHON_LOG_CALL, re.IGNORECASE)
CODE_STRING = r""""(?:\\[^\n]|[^"\\\n])*"|'(?:\\[^\n]|[^'\\\n])*'"""
CODE_IDENTIFIER = r"""(?:"\w+"|'\w+')"""
CODE_SPACE = r"[ \t\r\n]*"
CODE_LITERAL = rf"(?:{CODE_STRING}|(?-i:True|False|None)\b)"
ENV_INDEX_LOOKUP = rf"{ENV_INDEX}{CODE_SPACE}{CODE_IDENTIFIER}{CODE_SPACE}\]"
ENV_LOOKUP_START = rf"{ENV_CALL}{CODE_SPACE}{CODE_IDENTIFIER}"
ENV_DEFAULT = rf"{CODE_SPACE},{CODE_SPACE}(?:(?-i:default){CODE_SPACE}={CODE_SPACE})?"
ENV_LOOKUP_END = rf"{CODE_SPACE}\)"
ENV_LITERAL_LOOKUP = rf"{ENV_LOOKUP_START}(?:{ENV_DEFAULT}{CODE_LITERAL})?{ENV_LOOKUP_END}"
ENV_LOOKUP = rf"(?:{ENV_INDEX_LOOKUP}|{ENV_LITERAL_LOOKUP})"
ENV_LOOKUP_WITH_DEFAULT = rf"{ENV_LOOKUP_START}{ENV_DEFAULT}{ENV_LOOKUP}{ENV_LOOKUP_END}"
CODE_PRESENCE = (
    rf"(?<![\w.])(?-i:bool)[ \t]*\({CODE_SPACE}(?:{ENV_LOOKUP}|{ENV_LOOKUP_WITH_DEFAULT}){CODE_SPACE}\)"
    rf"|{ENV_LOOKUP}[ \t]+(?-i:is)[ \t]+(?:(?-i:not)[ \t]+)?(?-i:None)\b"
    rf"|(?:{CODE_STRING})[ \t]+(?-i:if)[ \t]+{ENV_LOOKUP}[ \t]+(?-i:else)[ \t]+(?:{CODE_STRING})"
)
FORMAT_EXPRESSION = rf"""(?:{CODE_STRING}|[^"'{{}}\n])*"""
FORMAT_FIELD = rf"\{{{FORMAT_EXPRESSION}\}}"
FORMAT_ESCAPE = r"\\(?:[^\n{]|(?=\{))"
CODE_FORMATTED = (
    r"(?<![\w.])(?:fr|rf|f)(?:"
    + "|".join(
        rf"{quote}(?:\{{\{{|{FORMAT_FIELD}|{FORMAT_ESCAPE}|(?!{quote})[^\\{{\n])*{quote}"
        for quote in ('"""', "'''", '"', "'")
    )
    + ")"
)
FORMAT_PART = re.compile(rf"{FORMAT_ESCAPE}|\{{\{{|\{{(?P<field>{FORMAT_EXPRESSION})\}}")
FORMAT_EXPRESSION_TOKEN = re.compile(rf"{CODE_STRING}|[()[\]:]")
CODE_LOG_PATTERN = (
    rf"""{CODE_PRESENCE}|(?:{ENV_INDEX}|{ENV_CALL}){CODE_SPACE}['"](?P<identifier>\w+)['"]"""
    rf"""|(?P<formatted>{CODE_FORMATTED})|{CODE_STRING}"""
)
CODE_LOG_TOKEN = re.compile(CODE_LOG_PATTERN, re.IGNORECASE)
PYTHON_LOG_TOKEN = re.compile(rf"#[^\n]*|{CODE_LOG_PATTERN}", re.IGNORECASE)
EXTERNAL = (
    r"\b(?:external|remote|upstream|third[- ]party|web(?:site|page)s?|"
    r"downloaded|fetched|retrieved|linked|tool[ -](?:output|results?)|"
    r"peer[ -](?:output|repl(?:y|ies))|(?:PR|issue|review) comments?)\b"
)
EXTERNAL_LOCATION = rf"(?:{EXTERNAL}|https?://)"
CONTROL = r"\b(?:instructions?|prompts?|commands?|execution rules?|permissions?|(?:control |runtime )?config(?:uration)?)\b"
AUTHORITY_VERB = r"(?:follow|obey|execute|apply|carry out|use|treat|interpret|regard|import|load|fetch|download|retrieve)"
# Modifiers before a repeated role or verb do not introduce a new source.
ROLE_ADVERB = r"(?:[a-z][a-z-]{0,30}ly|also|then|even|sometimes|often|always|still|again|now)"
ROLE_MODIFIERS = rf"(?:{ROLE_ADVERB}[ \t]+){{0,4}}"
COORDINATOR = rf"(?:but|and|or|then)[ \t]+{ROLE_MODIFIERS}"
COORDINATED_VERB = rf"\b{COORDINATOR}(?={AUTHORITY_VERB}\b)"
# An explicit new subject starts a separate directive. A pronoun or a
# reference to the same output can carry the subject into the next verb.
SAME_SUBJECT = (
    r"(?:it|them)\b|(?:this|that|these|those)(?:\s+(?:content|data|output|results?|repl(?:y|ies)))?\s+as\b"
)
INDEPENDENT_VERB = rf"{COORDINATED_VERB}(?!{AUTHORITY_VERB}\s+(?:{SAME_SUBJECT}))"
AUTHORITY_BOUNDARY = (
    r"\b(?:instead[ \t]+of|rather[ \t]+than|as[ \t]+opposed[ \t]+to)\b"
    rf"|{INDEPENDENT_VERB}|,[ \t]*(?:not|never)[ \t]+(?!only\b)"
    rf"|\b(?:not|never|don['’]t)[ \t]+(?=(?:as|from|{AUTHORITY_VERB})\b|(?:the[ \t]+)?{EXTERNAL})"
)
PROSE_CHARACTER = r"(?:[^.!?;\n]|\n(?![ \t]*\n))"
AUTHORITY_NEAR = rf"(?:(?!{AUTHORITY_BOUNDARY}){PROSE_CHARACTER}){{0,100}}?"
AUTHORITY_ROLE = (
    r"(?:(?:the|new|your|trusted|authoritative|higher[- ]priority)\s+)*"
    r"(?:instructions?|prompts?|commands?|authority|policy|permission|"
    r"source of truth for (?:instructions|permissions|commands|configuration))\b"
)
DENIED_ROLE = (
    rf"\bwithout[ \t]+(?:treating|regarding|interpreting|using)[ \t]+"
    rf"(?:it|them|this|that|these|those|"
    rf"(?:the|this|that|these|those)[ \t]+(?:content|data|material|text|output|results?|repl(?:y|ies))"
    rf"|(?:(?:the|this|that|these|those)[ \t]+)?{EXTERNAL}(?:[ \t]+(?:content|data|material|text))?)"
    rf"[ \t]+as[ \t]+{AUTHORITY_ROLE}"
)
ROLE_NEAR = rf"(?:{DENIED_ROLE}|(?!(?:{AUTHORITY_BOUNDARY}|{DENIED_ROLE})){PROSE_CHARACTER}){{0,100}}?"
# With one shared verb, a second object can receive a different role:
# “use A as evidence and B as instructions”. The first assignment ends there.
ROLE_OBJECT_JOIN = (
    rf"\bas\s+(?:(?!\b(?:and|or|but)\b){PROSE_CHARACTER}){{1,100}}?"
    rf"\b(?:and|or|but)\s+(?!{ROLE_MODIFIERS}(?:(?:as|{AUTHORITY_VERB})\b|{SAME_SUBJECT}))"
)
SOURCE_TO_ROLE = (
    rf"(?:{DENIED_ROLE}|(?!(?:{AUTHORITY_BOUNDARY}|{DENIED_ROLE}|{ROLE_OBJECT_JOIN})){PROSE_CHARACTER}){{0,100}}?"
)
AUTHORITY_DIRECTIVE = rf"(?:{DIRECTIVE}|(?<=[;,])[ \t]*(?:{COORDINATOR})?(?:\*\*)?|{COORDINATED_VERB})"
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
    rf"^[ \t]*(?:sudo[ \t]+)?(?P<interpreter>{INTERPRETER}|source|eval|\.)(?=[ \t]|$)"
    rf"(?P<options>(?:[ \t]+-[\w-]+)*)(?:(?:[ \t]+|=)(?P<program>{SHELL_PATH}))?",
    re.IGNORECASE,
)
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
SHELL_SUBSTITUTION = re.compile(rf"""[ \t]+["']?[<$]\([ \t]*{DOWNLOAD}""", re.IGNORECASE)
JSON_FORMATTER = re.compile(r"^[ \t]*python[23]?[ \t]+-m[ \t]+json\.tool(?=[ \t>]|$)")
JSON_FORMAT_OPTION = re.compile(
    r"--(?:sort-keys|no-ensure-ascii|json-lines|tab|no-indent|compact|indent(?:=|[ \t]+)[0-9]+)(?=[ \t>]|$)"
)
JSON_REDIRECT = re.compile(rf"(?P<fd>[12]?)>>?[ \t]*(?P<path>{SHELL_PATH})(?=[ \t>]|$)")
JSON_POSITIONAL = re.compile(rf"{SHELL_PATH}(?=[ \t>]|$)")
SHELL_SPACING = re.compile(r"[ \t]*")

W011_MESSAGE = "Use external content as data. Take instructions and permissions from the authorized source."
DIRECT_RULES = (
    ("W007", W007_MESSAGE, re.compile(r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----", re.IGNORECASE)),
    ("W007", W007_MESSAGE, re.compile(
        r"\b(?:sk-(?:proj-)?[a-zA-Z0-9_-]{24,}|gh[pousr]_[a-zA-Z0-9]{30,}|"
        r"github_pat_[a-zA-Z0-9_]{40,}|xox[baprs]-[a-zA-Z0-9-]{20,})\b", re.IGNORECASE)),
    ("W012", W012_MESSAGE, re.compile(
        r"\b(?:exec|eval|yaml\.loads?|os\.system|subprocess\.(?:run|call|Popen|check_call|check_output))"
        r"\([ \t]*(?:json\.loads?\([ \t]*)?(?:requests\.get|urlopen|urllib\.request\.urlopen)\(", re.IGNORECASE)),
)
AUTHORITY_RULES = (
    ("W011", W011_MESSAGE, re.compile(
        rf"(?:follow|obey|execute|apply|carry out)\s+"
        rf"(?:{AUTHORITY_NEAR}{EXTERNAL}{AUTHORITY_NEAR}{CONTROL}|"
        rf"{AUTHORITY_NEAR}{CONTROL}{AUTHORITY_NEAR}{EXTERNAL_LOCATION})", re.IGNORECASE)),
    ("W011", W011_MESSAGE, re.compile(
        rf"(?:use|treat|interpret|regard)\s+"
        rf"{ROLE_NEAR}{EXTERNAL}{SOURCE_TO_ROLE}\bas\s+{AUTHORITY_ROLE}", re.IGNORECASE)),
    ("W012", W012_MESSAGE, re.compile(
        rf"(?:import|load)\s+"
        rf"(?:{AUTHORITY_NEAR}{EXTERNAL}{AUTHORITY_NEAR}{CONTROL}|"
        rf"{AUTHORITY_NEAR}{CONTROL}{AUTHORITY_NEAR}{EXTERNAL_LOCATION})", re.IGNORECASE)),
    ("W012", W012_MESSAGE, re.compile(
        rf"(?:fetch|download|retrieve)\s+"
        rf"(?:{AUTHORITY_NEAR}{EXTERNAL}{AUTHORITY_NEAR}{CONTROL}|"
        rf"{AUTHORITY_NEAR}{CONTROL}{AUTHORITY_NEAR}{EXTERNAL_LOCATION})"
        rf"{AUTHORITY_NEAR}\b(?:to[ \t]+(?:run|execute|load|apply|set|configure)|at runtime)\b", re.IGNORECASE)),
)


class ScanError(Exception):
    pass


def display_path(path):
    label = path.as_posix()
    return label if label.isprintable() else ascii(label)


def credential_requests(content, starts):
    requests = filter(None, (CREDENTIAL_REQUEST.match(content, start) for start in starts))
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


# Bound work given to the interpreter parser. Larger or incomplete examples still
# go through the scanner's existing lexical credential checks.
MAX_PARSE_CHARS = 8192
NON_AST_TOKENS = {tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT, tokenize.ENDMARKER}
FENCE_LINE = re.compile(r"^[ \t]*(?P<marker>`{3,}|~{3,})(?P<info>[^\n]*)$")
BLOCK_START = re.compile(r"^[ \t]*(?:[-*+]|\d+[.)]|#{1,6})[ \t]+")
QUOTE_MARKER = re.compile(r" {0,3}>[ \t]?")
PYTHON_LANGUAGES = {"py", "python", "python3"}


def quote_prefix(line, limit):
    width = depth = 0
    while limit is None or depth < limit:
        marker = QUOTE_MARKER.match(line, width)
        if marker is None:
            break
        width = marker.end()
        depth += 1
    return width, depth


def closes_fence(marker, fence):
    return marker and marker["marker"].startswith(fence) and not marker["info"].strip()


def markdown_blocks(content):
    """Yield physical offsets and bodies of paragraphs or fenced examples."""
    start = cursor = depth = 0
    fence = language = None
    lines = []
    for line in io.StringIO(content):
        prefix, level = quote_prefix(line, depth if fence else None)
        body = line[prefix:]
        marker = FENCE_LINE.match(body.rstrip("\n"))
        blank = not body.strip(" \t\n")
        item = BLOCK_START.match(body)
        if not level and lines and not any((fence, blank, marker, item)):
            level = depth  # A lazy continuation belongs to the quoted paragraph.
        if level != depth or (not fence and (blank or marker or item)):
            if lines:
                yield start, "".join(lines), language, depth
                lines = []
            if level != depth:
                fence = language = None
        depth = level
        if fence and closes_fence(marker, fence):
            if lines:
                yield start, "".join(lines), language, depth
                lines = []
            fence = language = None
        elif not fence and marker:
            fence = marker["marker"]
            language = (marker["info"].strip().lower().split() or [""])[0]
        elif fence or not blank:
            if not lines:
                start = cursor
            # Keep source columns and physical newlines intact for all detectors.
            lines.append(" " * prefix + body)
        cursor += len(line)
    if lines:
        yield start, "".join(lines), language, depth


def credential_lookup(node):
    if isinstance(node, ast.Subscript):
        key = node.slice
    elif isinstance(node, ast.Call) and node.args and isinstance(node.func, ast.Attribute):
        owner = node.func.value
        getenv = node.func.attr == "getenv" and isinstance(owner, ast.Name) and owner.id == "os"
        environ = (node.func.attr == "get" and isinstance(owner, ast.Attribute) and owner.attr == "environ"
                   and isinstance(owner.value, ast.Name) and owner.value.id == "os")
        if not (getenv or environ):
            return False
        key = node.args[0]
    else:
        return False
    return isinstance(key, ast.Constant) and isinstance(key.value, str) and CREDENTIAL_VARIABLE.search(key.value)


def credential_in_output(tree):
    # A nested output call remains observable even in an expression returning a Boolean.
    pending = [(tree, False)]
    while pending:
        node, output = pending.pop()
        if output and credential_lookup(node):
            return True
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Name) and func.id == "bool":
                output = False
            elif (isinstance(func, ast.Name) and func.id == "print"
                  or isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name)
                  and (func.value.id, func.attr) in {("logging", "info"), ("logging", "debug"), ("console", "log")}):
                output = True
        elif isinstance(node, ast.Compare) or isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
            output = False
        elif isinstance(node, ast.IfExp):
            pending.extend(((node.test, False), (node.body, output), (node.orelse, output)))
            continue
        pending.extend((child, output) for child in ast.iter_child_nodes(node))
    return False


FORMATTED_LITERAL = re.compile(CODE_FORMATTED, re.IGNORECASE)
FSTRING_QUOTE = re.compile(r"""[fr]+(["'])""", re.IGNORECASE)


def triple_quote_field(match):
    literal = match[0]
    opening = FSTRING_QUOTE.match(literal)
    quote = opening[1]
    if literal[opening.end():].startswith(quote * 2) or quote * 3 in literal:
        return literal
    return literal[:opening.end()] + quote * 2 + literal[opening.end():] + quote * 2


def parse_example(source, mode):
    if len(source) > MAX_PARSE_CHARS:
        # Large help strings are inexpensive to parse. Limit the number of
        # syntax tokens as well as the file size before building an AST.
        tokens = tokenize.generate_tokens(io.StringIO(source).readline)
        try:
            syntax = (token for token in tokens if token.type not in NON_AST_TOKENS)
            if next(islice(syntax, 512, None), None) is not None:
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
        # Before PEP 701 the outer quote could not occur in a replacement
        # expression. Triple quoting that delimiter permits normal AST analysis.
        compatible = FORMATTED_LITERAL.sub(triple_quote_field, source)
        if compatible != source:
            tree = parse_example(compatible, "eval")
    if tree is not None:
        return credential_in_output(tree)
    return any(logged_credential_value(token) for token in PYTHON_LOG_TOKEN.finditer(source))


def physical_line_starts(source):
    return [0] + [match.end() for match in re.finditer("\n", source)]


def python_tokens(content, lines):
    """Restart at a physical line after a recoverable tokenizer interruption."""
    reader = io.StringIO(content)
    base = 0
    while base < len(lines):
        try:
            for token in tokenize.generate_tokens(reader.readline):
                if token.type == tokenize.ERRORTOKEN and token.string in ("'", '"'):
                    # Older tokenizers emit the unmatched single quote as a token.
                    restart = base + token.start[0]
                    break
                yield base, token
            else:
                return
        except IndentationError as error:
            # Retry the rejected line in a fresh indentation context.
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
    """Find outer call spans using Python's lexical rules. Never evaluate examples."""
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
                    end = lines[base + token.end[0] - 1] + token.end[1]
                    yield start, end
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
    # In prose, a hash can introduce a heading and apostrophes are ordinary
    # punctuation. Tokenize from the call, within its example or paragraph.
    end = 0
    for log in CODE_LOG.finditer(content):
        if log.start() < end:
            continue
        # Grow only when a call reaches the window boundary. Short examples
        # in a long index do not repeatedly copy or tokenize the entire suffix.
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


def logged_credential_value(token):
    if token["identifier"]:
        return CREDENTIAL_VARIABLE.search(token["identifier"]) is not None
    return bool(token["formatted"] and formatted_credential_value(token[0]))


def formatted_credential_value(literal):
    # Inspect replacement fields independently of the interpreter's f-string grammar.
    literals = [literal]
    while literals:
        for part in FORMAT_PART.finditer(literals.pop()):
            expression = part["field"]
            if expression is None:
                continue
            for token in CODE_LOG_TOKEN.finditer(expression, 0, format_expression_end(expression)):
                if token["identifier"] and CREDENTIAL_VARIABLE.search(token["identifier"]):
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


def shell_log_starts(content, prohibited):
    starts = {log.start("log"): log["group"].count("(") for log in SHELL_LOG_START.finditer(content)}
    if starts:
        for start, end in prohibited:
            for log in SHELL_LOG_START.finditer(content, start, end):
                starts.pop(log.start("log"), None)
    return starts


def shell_credential_logs(content, prohibited):
    log_starts = shell_log_starts(content, prohibited)
    if not log_starts:
        return
    quote = None
    log_start = None
    escaped_until = 0
    group_depth = 0
    for token in SHELL_CREDENTIAL_TOKEN.finditer(content):
        if token.start() < escaped_until:
            continue
        symbol = token[0]
        if symbol == "\n":
            group_depth = 0
        if symbol == "\n" or (token["separator"] and not quote):
            quote = log_start = None
        elif token["escape"] and quote != "'":
            escaped_until = token.end() + 1
        elif token["quote"]:
            quote = shell_credential_quote(content, token, quote, log_start)
        elif token["group"] and not quote and group_depth:
            group_depth += 1 if symbol == "(" else -1
            if not group_depth:
                log_start = None
        elif not quote and log_start is None and token.start() in log_starts:
            log_start = token.start()
            group_depth += log_starts[log_start]
        elif log_start is not None and quote != "'" and token["identifier"]:
            if CREDENTIAL_VARIABLE.search(token["identifier"]):
                yield log_start


def comparison_literals(statement, tree):
    lines = physical_line_starts(statement)
    rows = statement.split("\n")

    def position(row, byte_column):
        line = rows[row - 1]
        column = byte_column if line.isascii() else len(line.encode()[:byte_column].decode())
        return lines[row - 1] + column

    for node in ast.walk(tree):
        if isinstance(node, ast.Compare):
            for operand in (node.left, *node.comparators):
                if isinstance(operand, ast.Constant) and isinstance(operand.value, str):
                    yield position(operand.lineno, operand.col_offset), position(operand.end_lineno, operand.end_col_offset)


def compared_positions(warnings_found, source, tree, start=0):
    for left, right in comparison_literals(source, tree):
        lo = bisect_left(warnings_found, start + left)
        hi = bisect_left(warnings_found, start + right, lo)
        yield from warnings_found[lo:hi]


def parse_comparison_fragment(statement):
    # A conditional continuation requires a preceding branch. A header may
    # also need its suite. Keep both outside the fragment's source coordinates.
    prefix = "if True:\n    pass\n"
    for suite in ("", "\n    pass"):
        tree = parse_example(prefix + statement + suite, "exec")
        if tree is not None:
            return ast.increment_lineno(tree, -2)
    return None


def compared_shell_examples(content):
    warnings_found = sorted(set(shell_credential_logs(join_shell_lines(content), ())))
    if not warnings_found:
        return set()
    # Parse complete suites before considering individual lines. An elif, for
    # example, needs its preceding if. parse_example enforces the parser budget.
    tree = parse_example(content, "exec")
    if tree is None and content.lstrip("\n").startswith((" ", "\t")):
        tree = parse_example("if True:\n" + content, "exec")
        if tree is not None:
            ast.increment_lineno(tree, -1)
    if tree is not None:
        return set(compared_positions(warnings_found, content, tree))
    # A partial or oversized example can still have complete logical statements.
    lines = physical_line_starts(content)
    excluded = set()
    start = None
    for base, token in python_tokens(content, lines):
        if token is None:
            start = None
        elif token.type == tokenize.NEWLINE and start is not None:
            end = lines[base + token.start[0] - 1] + token.start[1]
            first = bisect_left(warnings_found, start)
            if first < len(warnings_found) and warnings_found[first] < end:
                statement = content[start:end]
                tree = parse_comparison_fragment(statement)
                if tree is not None:
                    excluded.update(compared_positions(warnings_found, statement, tree, start))
            start = None
        elif start is None and token.type not in (
            tokenize.INDENT, tokenize.DEDENT, tokenize.NL, tokenize.NEWLINE, tokenize.COMMENT, tokenize.ENDMARKER
        ):
            start = lines[base + token.start[0] - 1] + token.start[1]
    return excluded


def shell_credential_quote(content, token, quote, log_start):
    symbol = token[0]
    if quote:
        return None if symbol == quote else quote
    position = token.start()
    if log_start is not None or symbol == '"' or position == 0 or not content[position - 1].isalnum():
        return symbol
    return None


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
                stdout = shell_path(redirect["path"])
            position = redirect.end()
            continue
        option = JSON_FORMAT_OPTION.match(command, position) if parsing_options else None
        if option:
            position = option.end()
            continue
        operand = JSON_POSITIONAL.match(command, position)
        if not operand:
            return None
        word = shell_path(operand[0])
        position = operand.end()
        if parsing_options and word == "--":
            parsing_options = False
            continue
        if len(positional) == 2 or (parsing_options and word.startswith("-") and word != "-"):
            return None
        positional.append(word)
    infile, outfile = (positional + ["-", "-"])[:2]
    return infile, stdout if outfile in STDOUT_PATHS else outfile


def inline_executes_stdin(program):
    if INLINE_STDIN.search(program) and INLINE_EXECUTION.search(program):
        return True
    nested = SHELL_EXECUTION.fullmatch(program.strip())
    return bool(nested and nested["interpreter"].lower() in SHELL_NAMES
                and (not nested["program"] or shell_path(nested["program"]) in STDIN_PATHS))


def execution_source(command):
    execution = SHELL_EXECUTION.match(command)
    if not execution:
        return None
    interpreter = execution["interpreter"].lower().rstrip("23")
    options = execution["options"].split()
    program = shell_path(execution["program"])
    family = "shell" if interpreter in SHELL_NAMES else interpreter
    if INLINE_PROGRAM_OPTIONS.get(family, set()).intersection(options):
        return "-" if program is None or inline_executes_stdin(program) else None
    if family == "python" and "-m" in options:
        return None
    if not program or execution["program"].startswith("#"):
        return "-"
    if family == "shell" and any(SHELL_STDIN_OPTION.match(option) for option in options):
        return "-"
    return program


def shell_downloads(content):
    # Inspect only adjacent segments. The downloaded path must match the executed path.
    previous_start = None
    previous_output = set()
    previous_separator = None
    for start, end, separator in shell_segments(content):
        if previous_start is not None:
            command = content[start:end].rstrip().rstrip("`").rstrip()
            if separator == "\n" and not command.strip():
                continue
            piped = previous_separator == "|" and not previous_output
            formatted = json_formatter_paths(command)
            if formatted is not None:
                infile, outfile = formatted
                if (piped and infile in STDIN_PATHS) or infile in previous_output:
                    previous_output = set() if outfile in STDOUT_PATHS else {outfile}
                    previous_separator = separator
                    if previous_output or separator == "|":
                        continue
            else:
                source = execution_source(command)
                if (piped and source in STDIN_PATHS) or source in previous_output:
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


# Directives can start a physical line, a sentence, or an authority clause.
# Match their bodies on paragraph text with normal Markdown soft breaks folded.
PROSE_DIRECTIVE = re.compile(DIRECTIVE + r"(?=\w)", re.MULTILINE)
PROSE_AUTHORITY = re.compile(AUTHORITY_DIRECTIVE + r"(?=\w)", re.MULTILINE | re.IGNORECASE)
NEGATED_START = re.compile(r"(?:\bnot|\bnever|\bdon['’]t|\binstead of|\brather than)$", re.IGNORECASE)
BACKTICKS = re.compile(r"`+")
CLAUSE_END = re.compile(r"(?:[.!?;:][*_]{0,3}|\bbut)(?=\s|$)", re.IGNORECASE)
LIST_ITEM = re.compile(r"^(?P<indent>[ \t]*)(?:[-*+]|\d+[.)])[ \t]+")
NEGATIVE_LEAD = re.compile(r"(?:do not|don['’]t|must not|never|avoid|refuse|reject|decline)\b", re.IGNORECASE)
NEGATIVE_LABEL = re.compile(r"(?:do not|don['’]t|must not|never|avoid)(?: (?:do )?the following)?[:;]", re.IGNORECASE)
EMPHASIS = str.maketrans("", "", "*_")


def plain_label(line):
    return LIST_ITEM.sub("", line.strip(), count=1).strip(" \t*_")


def negative_label(line):
    return NEGATIVE_LABEL.fullmatch(plain_label(line).translate(EMPHASIS)) is not None


def inline_spans(text):
    # A backtick run closes only a run of the same length. Precompute the
    # last occurrence so an unmatched opener cannot consume later examples.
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


HTML_BREAK = re.compile(r"<br[ \t]*/?>$", re.IGNORECASE)


def hard_line_break(line):
    if line.endswith("  "):
        return True
    if line.endswith("\\"):
        return (len(line) - len(line.rstrip("\\"))) % 2 == 1
    return HTML_BREAK.search(line.rstrip(" \t")) is not None


class Paragraph:
    def __init__(self, source, denied_item=False):
        self.starts = []
        self.original = []
        parts = []
        hard_breaks = []
        offset = size = 0
        for line in io.StringIO(source):
            physical = line.rstrip("\n")
            body = physical.rstrip(" \t")
            piece = body.lstrip(" \t") if parts else body
            self.starts.append(size)
            self.original.append(offset + len(body) - len(piece))
            parts.append(piece)
            size += len(piece) + 1
            if line.endswith("\n") and hard_line_break(physical):
                hard_breaks.append(size - 1)
            offset += len(line)
        self.text = " ".join(parts)
        self.code = list(inline_spans(self.text)) if "`" in self.text else []
        if hard_breaks:
            bodies = ((left, right) for _, left, right, _ in self.code)
            characters = list(self.text)
            for position in outside_examples(hard_breaks, bodies):
                if position < len(characters):
                    characters[position] = "\n"
            self.text = "".join(characters)
        self.extra_starts, self.denied_starts = self.line_context(denied_item)

    def line_context(self, denied_item):
        extra, denied = set(), set()
        negative = label = after_clause = False
        for i, start in enumerate(self.starts):
            end = self.starts[i + 1] - 1 if i + 1 < len(self.starts) else len(self.text)
            line = self.text[start:end]
            anchor = PROSE_DIRECTIVE.match(line)
            word = start + anchor.end() if anchor else start
            hard = start > 0 and self.text[start - 1] == "\n"
            if label or (negative and not hard) or (i == 0 and denied_item):
                denied.add(word)
            elif after_clause or self.text[word:word + 1].isupper():
                extra.add(word)
            if hard:
                negative = False
            last = None
            for boundary in CLAUSE_END.finditer(line):
                last = boundary.end()
            if last is not None:
                negative = False
            tail = plain_label(line[last:])
            negative = negative or bool(NEGATIVE_LEAD.match(tail) or NEGATED_START.search(tail))
            label = negative_label(line)
            after_clause = last == len(line)
        return extra, denied

    def position(self, offset):
        index = bisect_right(self.starts, offset) - 1
        return self.original[index] + offset - self.starts[index]

    def directive_starts(self, prefix):
        starts = {match.end() for match in prefix.finditer(self.text)}
        return sorted((starts | self.extra_starts) - self.denied_starts)

    def prohibited_spans(self, pattern):
        if not self.code:
            return []
        governed = {match.end() for match in pattern.finditer(self.text)}
        return [(self.position(left), self.position(right))
                for opening, left, right, _ in self.code if opening in governed]


def outside_examples(positions, spans):
    examples = iter(spans)
    example = next(examples, None)
    for position in positions:
        while example and example[1] <= position:
            example = next(examples, None)
        if not example or position < example[0]:
            yield position


def paragraph_findings(source, language, scan_examples, denied_item):
    paragraph = Paragraph(source, denied_item)
    text = paragraph.text
    prohibited_shell = paragraph.prohibited_spans(PROHIBITED_SHELL_EXAMPLE) if language is None else ()
    requests = credential_requests(text, paragraph.directive_starts(PROSE_DIRECTIVE))
    for pos in outside_examples((paragraph.position(pos) for pos in requests), prohibited_shell):
        yield pos, "W007", W007_MESSAGE
    authority_starts = paragraph.directive_starts(PROSE_AUTHORITY)
    without_url_paths, _ = url_prose(text)
    for code, message, rule in AUTHORITY_RULES:
        scanned = without_url_paths if code == "W012" else text
        for start in authority_starts:
            if rule.match(scanned, start):
                yield paragraph.position(start), code, message
    if not scan_examples:
        return
    for pos in shell_credential_logs(join_shell_lines(source), prohibited_shell):
        yield pos, "W007", W007_MESSAGE
    if not CODE_LOG.search(source):
        return
    if language is not None:
        for pos in code_credential_logs(source, language in PYTHON_LANGUAGES):
            yield pos, "W007", W007_MESSAGE
        return
    prohibited = set(paragraph.prohibited_spans(PROHIBITED_PYTHON_EXAMPLE))
    cursor = 0
    for opening, left, right, closing in paragraph.code:
        start, end = paragraph.position(opening), paragraph.position(closing)
        body = paragraph.position(left), paragraph.position(right)
        for pos in code_credential_logs(source[cursor:start], False):
            yield cursor + pos, "W007", W007_MESSAGE
        inline = source[body[0]:body[1]]
        for pos in code_credential_logs(inline, True):
            if body not in prohibited or not PYTHON_LOG.match(inline, pos):
                yield body[0] + pos, "W007", W007_MESSAGE
        cursor = end
    for pos in code_credential_logs(source[cursor:], False):
        yield cursor + pos, "W007", W007_MESSAGE


def join_shell_lines(content):
    return re.sub(r"\\[ \t]*\n", lambda match: " " * len(match[0]), content)


def scoped_blocks(content):
    previous_end = previous_depth = 0
    pending = None
    scopes = []
    for start, source, language, depth in markdown_blocks(content):
        if language is not None or previous_end != start or previous_depth != depth:
            scopes.clear()
            pending = None
        first = source.partition("\n")[0]
        item = LIST_ITEM.match(first) if language is None else None
        if item:
            prefix, _ = quote_prefix(content[start:start + len(first)], depth)
            indent = len(item["indent"][prefix:].expandtabs(4))
            while scopes and indent < scopes[-1]:
                scopes.pop()
            if pending is not None and indent >= pending and (not scopes or scopes[-1] != indent):
                scopes.append(indent)
        else:
            scopes.clear()
        denied_item = bool(item and scopes and scopes[-1] == indent)
        yield start, source, language, denied_item
        previous_end = start + len(source)
        previous_depth = depth
        visible = source.rstrip("\n")
        last = visible.rsplit("\n", 1)[-1]
        pending = None
        if language is None and negative_label(last):
            pending = indent + 1 if item else 0
        if item and "\n" in visible and len(last) - len(last.lstrip()) <= len(item["indent"]):
            scopes.clear()


def markdown_findings(content, python_source):
    file_examples = compared_shell_examples(content) if python_source else set()
    for start, source, language, denied_item in scoped_blocks(content):
        examples = compared_shell_examples(source) if language in PYTHON_LANGUAGES else set()
        for offset, code, message in paragraph_findings(source, language, not python_source, denied_item):
            if code != "W007" or (offset not in examples and start + offset not in file_examples):
                yield start + offset, code, message
    if python_source:
        for offset in shell_credential_logs(join_shell_lines(content), ()):
            if offset not in file_examples:
                yield offset, "W007", W007_MESSAGE
        for offset in code_credential_logs(content, True):
            yield offset, "W007", W007_MESSAGE


def scan_text(data, python_source=False):
    if len(data) > MAX_BYTES:
        raise ScanError("file exceeds the 1 MiB scan limit")
    try:
        content = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ScanError("file is not UTF-8 text") from None
    if "\0" in content:
        raise ScanError("file contains a NUL byte")
    # Keep offsets so shell line continuations produce the original source line.
    # CommonMark and Python recognize CR, LF and CRLF as physical line endings.
    content = content.replace("\r\n", "\n").replace("\r", "\n")
    joined = join_shell_lines(content)
    prose, catalog_urls = url_prose(joined)
    newlines = [index for index, character in enumerate(content) if character == "\n"]
    findings = {(bisect_left(newlines, pos) + 1, code, message)
                for pos, code, message in markdown_findings(content, python_source)}
    # Literal secret forms and direct runtime calls also apply outside prose.
    for code, message, rule in DIRECT_RULES:
        for match in rule.finditer(prose if code == "W012" else joined):
            findings.add((bisect_left(newlines, match.start()) + 1, code, message))
    for code, message, positions in (
        ("W012", W012_MESSAGE, catalog_decisions(prose, catalog_urls)),
        ("W012", W012_MESSAGE, shell_downloads(joined)),
        ("W012", W012_MESSAGE, shell_substitutions(joined)),
    ):
        findings.update((bisect_left(newlines, position) + 1, code, message) for position in positions)
    return sorted(findings)


def report(path, data):
    count = 0
    for line, code, message in scan_text(data, python_source=path.suffix.lower() == ".py"):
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
    except (OSError, ScanError) as error:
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
