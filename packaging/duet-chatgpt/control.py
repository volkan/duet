#!/usr/bin/env python3
"""Record a native ChatGPT Duet loop. Never invoke agents, models, or networks."""

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile


KIND = "duet.chatgpt.run"
ROLES = ("reviewer", "coder")
STOP_REASONS = ("user_stop", "capability_unavailable", "verification_failed")
FENCE_LINE = re.compile(r"(`{3,}|~{3,})(.*)")
LIST_MARKER = re.compile(r"([-+*]|[0-9]{1,9}[.)])( +|$)")
BLOCK_INTERRUPT = re.compile(r"(?:>|#{1,6}(?: |$)|(?:- *){3,}$|(?:\* *){3,}$|(?:_ *){3,}$)")
RATIONALE_LINE = re.compile(
    r"(?:\*\*)?(?:LGTM\s+rationale|Rationale)(?:\*\*)?\s*:\s*(.*)$", re.IGNORECASE,
)


def _list_prefix(content, in_paragraph, following):
    marker = LIST_MARKER.match(content)
    if not marker or BLOCK_INTERRUPT.match(content):
        return 0
    if marker.end() == len(content) and not following.strip(" \t"):
        return 0
    # Only a nonempty bullet or a list starting at one can interrupt a paragraph.
    if in_paragraph and (marker.end() == len(content)
                         or marker[1] not in ("-", "+", "*", "1.", "1)")):
        return 0
    padding = len(marker[2])
    return len(marker[1]) + (padding if 1 <= padding <= 4 else 1)


def _continues_paragraph(content, *, in_list):
    if BLOCK_INTERRUPT.match(content) or FENCE_LINE.fullmatch(content):
        return False
    if in_list:
        return not LIST_MARKER.match(content)
    return not (_list_prefix(content, True, "") or re.fullmatch(r"-+|=+", content))


def _inside_fence(lines):
    fence = ""
    list_indent = 0
    in_paragraph = False
    for index, source in enumerate(lines):
        line = source.expandtabs(4)
        content = line.lstrip(" ")
        if not content:
            in_paragraph = False
            continue
        indent = len(line) - len(content)
        if indent < list_indent:
            # A list paragraph can continue without indentation, but a code block cannot.
            if in_paragraph and _continues_paragraph(content, in_list=True):
                continue
            list_indent = 0
            fence = ""
            in_paragraph = False
        if not fence and not list_indent and indent < 4:
            following = lines[index + 1] if index + 1 < len(lines) else ""
            prefix = _list_prefix(content, in_paragraph, following)
            if prefix:
                list_indent = indent + prefix
        body = line[list_indent:]
        marker = None if body.startswith("    ") else FENCE_LINE.fullmatch(body.lstrip(" "))
        if fence:
            if marker and marker[1].startswith(fence) and not marker[2].strip(" "):
                fence = ""
            continue
        if marker and (marker[1][0] == "~" or "`" not in marker[2]):
            fence = marker[1]
        in_paragraph = bool(body) and not fence and not BLOCK_INTERRUPT.match(body.lstrip(" "))
    # The unindented approval after a blank line ends any enclosing list item.
    return bool(fence and not list_indent)


def proposes_agreement(text):
    lines = text.replace("\r\n", "\n").replace("\r", "\n").rstrip(" \t\n").split("\n")
    if not re.fullmatch(r" {0,3}<<<LGTM>>>", lines[-1]):
        return False
    start = len(lines) - 1
    while start > 0 and lines[start - 1].strip(" \t"):
        start -= 1
    if start == len(lines) - 1:
        return False
    match = RATIONALE_LINE.fullmatch(lines[start])
    if not match or _inside_fence(lines[:start]):
        return False
    rationale = [match[1]]
    for source in lines[start + 1:-1]:
        line = source.expandtabs(4)
        content = line.strip(" ")
        if (line.startswith("    ") or content == "<<<LGTM>>>"
                or not _continues_paragraph(content, in_list=False)):
            return False
        rationale.append(content)
    return len(re.sub(r"\s+", " ", " ".join(rationale)).strip()) >= 20


def fingerprint(paths):
    digest = hashlib.sha256()
    names = sorted(set(str(Path(path)) for path in paths))
    for name in names:
        path = Path(name)
        if path.is_symlink() or not path.is_file():
            raise ValueError("fingerprint inputs must be regular, non-symlink files")
        content = path.read_bytes()
        label = name.encode("utf-8")
        for value in (label, content):
            digest.update(len(value).to_bytes(8, "big"))
            digest.update(value)
    return digest.hexdigest()


def write_atomic(path, text):
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False,
        ) as stream:
            temporary = Path(stream.name)
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(str(temporary), str(path))
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def save(run_dir, state):
    write_atomic(run_dir / "state.json", json.dumps(state, indent=2) + "\n")


def load(run_dir):
    state = json.loads((run_dir / "state.json").read_text(encoding="utf-8"))
    if (not isinstance(state, dict) or state.get("kind") != KIND
            or state.get("schema_version") != 1):
        raise ValueError("not a native ChatGPT Duet state document")
    if (type(state.get("turn_limit")) is not int or state["turn_limit"] < 2
            or not isinstance(state.get("history"), list)
            or not isinstance(state.get("peers"), dict)
            or set(state["peers"]) != set(ROLES)):
        raise ValueError("invalid native ChatGPT Duet state")
    return state


@contextmanager
def mutation(run_dir):
    # A stale lock needs inspection; never steal another coordinator's lock.
    lock = run_dir / ".control.lock"
    descriptor = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        os.close(descriptor)
        yield load(run_dir)
    finally:
        lock.unlink()


def status(state):
    finished = state["finished_reason"]
    count = len(state["history"])
    return {
        "schema_version": 1, "kind": "duet.chatgpt.status",
        "completed_turns": count, "turn_limit": state["turn_limit"],
        "next_turn": None if finished else count + 1,
        "next_role": None if finished else ROLES[count % 2],
        "peers_bound": {role: bool(state["peers"][role]) for role in ROLES},
        "finished_reason": finished,
    }


def initialize(args):
    task = args.task_file.read_text(encoding="utf-8")
    if not task.strip() or args.turns < 2:
        raise ValueError("a nonempty task and at least two turns are required")
    args.run_dir.mkdir(mode=0o700, parents=True, exist_ok=False)
    state = {
        "schema_version": 1, "kind": KIND, "task": task,
        "turn_limit": args.turns, "peers": dict.fromkeys(ROLES),
        "history": [], "finished_reason": None,
    }
    save(args.run_dir, state)
    return state


def bind(state, args):
    if state["finished_reason"] or state["history"]:
        raise ValueError("cannot bind peers after turns have started or the run has ended")
    if not args.agent_id.strip():
        raise ValueError("native peer handle must be nonempty")
    if state["peers"][args.role] == args.agent_id:
        return
    if state["peers"][args.role] is not None:
        raise ValueError("cannot replace an existing native peer handle")
    if args.agent_id in state["peers"].values():
        raise ValueError("reviewer and coder must have distinct native handles")
    state["peers"][args.role] = args.agent_id


def record(state, args):
    if state["finished_reason"]:
        raise ValueError("run is terminal; start a new run for an authorized continuation")
    expected = status(state)
    if args.turn != expected["next_turn"] or args.role != expected["next_role"]:
        raise ValueError("stale turn number or wrong speaker")
    if not all(state["peers"].values()) or state["peers"][args.role] != args.agent_id:
        raise ValueError("turn must come from the bound native peer; bind both roles first")
    if not re.fullmatch(r"[a-f0-9]{64}", args.revision):
        raise ValueError("revision must be the SHA-256 fingerprint of the inspected inputs")
    reply = args.reply_file.read_text(encoding="utf-8")
    if not reply.strip():
        raise ValueError("a complete reply or failure diagnostic is required")
    approval = args.outcome == "success" and proposes_agreement(reply)
    previous = state["history"][-1] if state["history"] else None
    entry = {
        "turn": args.turn, "role": args.role, "agent_id": args.agent_id,
        "outcome": args.outcome, "revision": args.revision,
        "reply": reply, "approval_proposed": approval,
    }
    state["history"].append(entry)
    if args.outcome != "success":
        state["finished_reason"] = "timeout" if args.outcome == "timeout" else "peer_error"
    elif (approval and previous and previous["approval_proposed"]
          and previous["revision"] == args.revision):
        state["finished_reason"] = "converged"
    elif args.turn >= state["turn_limit"]:
        state["finished_reason"] = "max_turns"


def transcript(state):
    lines = ["# Duet", "", "Stop reason: " + str(state["finished_reason"]), ""]
    for entry in state["history"]:
        reply = entry["reply"]
        # Contain peer output as data even when a reply contains Markdown fences.
        longest = max((len(x) for x in re.findall(r"`+", reply)), default=0)
        fence = "`" * max(3, longest + 1)
        lines.extend([
            "## Turn {}: {} ({})".format(entry["turn"], entry["role"], entry["outcome"]),
            "", "Revision: " + entry["revision"], "", fence + "text", reply, fence, "",
        ])
    return "\n".join(lines)


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    commands = result.add_subparsers(dest="command", required=True)
    for name in ("init", "bind", "record", "status", "stop", "transcript"):
        command = commands.add_parser(name)
        command.add_argument("--run-dir", type=Path, required=True)
        if name == "init":
            command.add_argument("--task-file", type=Path, required=True)
            command.add_argument("--turns", type=int, default=6)
        if name in ("bind", "record"):
            command.add_argument("--role", choices=ROLES, required=True)
            command.add_argument("--agent-id", required=True)
        if name == "record":
            command.add_argument("--turn", type=int, required=True)
            command.add_argument("--reply-file", type=Path, required=True)
            command.add_argument("--revision", required=True)
            command.add_argument("--outcome", choices=("success", "error", "timeout"), required=True)
        if name == "stop":
            command.add_argument("--reason", choices=STOP_REASONS, required=True)
    hashing = commands.add_parser("fingerprint")
    hashing.add_argument("files", nargs="+", type=Path)
    return result


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.command == "fingerprint":
            print(fingerprint(args.files))
            return 0
        if args.command == "init":
            state = initialize(args)
        elif args.command in ("bind", "record", "stop"):
            with mutation(args.run_dir) as state:
                if args.command == "bind":
                    bind(state, args)
                elif args.command == "record":
                    record(state, args)
                elif (not state["finished_reason"]
                      or (args.reason == "verification_failed"
                          and state["finished_reason"] in ("converged", "max_turns"))):
                    state["finished_reason"] = args.reason
                save(args.run_dir, state)
        else:
            state = load(args.run_dir)
        if args.command == "transcript":
            print(transcript(state))
        else:
            print(json.dumps(status(state)))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print("[duet-chatgpt] " + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
