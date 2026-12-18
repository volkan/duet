"""Export an allowlisted run summary to stdout. Never send or modify a run."""

import argparse
import json
from pathlib import Path
import re
import sys


def summary(state):
    if (not isinstance(state, dict) or state.get("kind") != "duet.chatgpt.run"
            or type(state.get("schema_version")) is not int or state["schema_version"] != 1
            or type(state.get("turn_limit")) is not int or not 2 <= state["turn_limit"] <= 64
            or not isinstance(state.get("history"), list) or len(state["history"]) > 64
            or state["finished_reason"] not in (None, "converged", "max_turns", "timeout",
                                                "peer_error", "user_stop", "verification_failed",
                                                "capability_unavailable")):
        raise ValueError("unsupported run")
    history = []
    revisions = {}
    for item in state["history"]:
        if (not isinstance(item, dict) or type(item["turn"]) is not int
                or not 1 <= item["turn"] <= 64 or item["role"] not in ("reviewer", "coder")
                or item["outcome"] not in ("success", "error", "timeout")
                or type(item["approval_proposed"]) is not bool
                or not isinstance(item["revision"], str)
                or not re.fullmatch(r"[a-f0-9]{64}", item["revision"])):
            raise ValueError("unsupported turn")
        history.append({
            "turn": item["turn"], "role": item["role"], "outcome": item["outcome"],
            "revision": revisions.setdefault(item["revision"], len(revisions) + 1),
            "approval_proposed": item["approval_proposed"],
        })
    reason = state["finished_reason"]
    return {
        "schema_version": 1, "turn_limit": state["turn_limit"], "history": history,
        "finished_reason": reason,
        "verification": "failed" if reason == "verification_failed" else "unknown",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-dir", required=True, type=Path)
    args = parser.parse_args()
    try:
        state = json.loads((args.run_dir / "state.json").read_text(encoding="utf-8"))
        print(json.dumps(summary(state)))
    except (OSError, KeyError, ValueError, RecursionError):
        print("Cannot summarize this run. Check the native state and 2–64 turn limit.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
