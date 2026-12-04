#!/usr/bin/env python3
"""Verify duet's reasoning-effort translation layer end-to-end.

Six duet-abstraction levels (`minimal`, `low`, `medium`, `high`, `xhigh`,
`max`) map to backend-specific cmd-line flags / values via constants in
`duet.py`:
`REASONING_LEVELS`, backend reasoning maps, and backend prompt-prefix maps.
Drift between any of them is a P0 because the user-facing flag values silently
lie about which effort is in use.

This script monkey-patches `_run` so no agent is actually invoked, walks every
level, and asserts:
  - claude is invoked with `--effort <mapped>` for that level
  - codex is invoked with `-c model_reasoning_effort=<level>` for every
    explicitly requested level
  - copilot is invoked with `--effort <mapped>`
  - agy is invoked with `--effort <level>` for explicit supported levels
  - opencode v1 carries the level as `--variant <level>`; v2 uses
    `-m model#<level>` (identity map; v2 errors on an unknown variant)
  - OpenCode v2 uses native defaults or prompt nudges without an explicit model
  - gemini is invoked without any effort flag, because Gemini CLI has no
    documented reasoning-effort option
  - the system-prompt prefix contains the right reasoning-nudge marker for
    `high` (`think hard`), `xhigh` (`think very hard`), and `max`
    (`ultrathink`); minimal/low/medium have no nudge

Exits 0 on full match, 1 on any row mismatch (with the offending rows
flagged in the printed table). CLAUDE.md's reasoning-translation invariant
points here as the canonical regression check; rerun after touching these
constants.

Was previously an inline Python one-liner inside `examples/self-review.yaml`;
promoted to a standalone script when that example was deleted.
"""
from __future__ import annotations

import importlib.util
import json
import pathlib
import sys
import tempfile
from unittest import mock


# Per-level expectations. `prefix_marker` is a substring that MUST appear
# near the start of the claude/gemini system-prompt prefix; for levels without
# a reasoning nudge it's the literal sentinel "sys" we pass in below.
EXPECTED = {
    "minimal": {"prefix_marker": "sys",        "effort": "low",    "codex_arg": "model_reasoning_effort=minimal", "copilot_effort": "none",   "opencode_variant": "minimal", "gemini_arg": "(none)"},
    "low":     {"prefix_marker": "sys",        "effort": "low",    "codex_arg": "model_reasoning_effort=low",     "copilot_effort": "low",    "opencode_variant": "low",     "gemini_arg": "(none)"},
    "medium":  {"prefix_marker": "sys",        "effort": "medium", "codex_arg": "model_reasoning_effort=medium",  "copilot_effort": "medium", "opencode_variant": "medium",  "gemini_arg": "(none)"},
    "high":    {"prefix_marker": "think hard", "effort": "high",   "codex_arg": "model_reasoning_effort=high",    "copilot_effort": "high",   "opencode_variant": "high",    "gemini_arg": "(none)"},
    "xhigh":   {"prefix_marker": "think very", "effort": "xhigh",  "codex_arg": "model_reasoning_effort=xhigh",   "copilot_effort": "xhigh",  "opencode_variant": "xhigh",   "gemini_arg": "(none)"},
    "max":     {"prefix_marker": "ultrathink", "effort": "max",    "codex_arg": "model_reasoning_effort=max",     "copilot_effort": "max",    "opencode_variant": "max",     "gemini_arg": "(none)"},
}


def _load_duet() -> object:
    duet_path = pathlib.Path(__file__).resolve().parent.parent / "duet.py"
    if not duet_path.is_file():
        sys.exit(f"could not find duet.py next to scripts/ (looked at {duet_path})")
    spec = importlib.util.spec_from_file_location("duet_under_test", duet_path)
    assert spec is not None and spec.loader is not None
    m = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = m
    spec.loader.exec_module(m)
    return m


def _agy_effort(m, captured, level):
    agent = m.Agent(name="a", backend="agy", role="reviewer", model="example-model")
    partner = m.Agent(name="p", backend="codex", role="coder")
    cfg = m.DuetConfig(
        cwd=pathlib.Path("."), agents=[partner, agent], reasoning=level,
        permission_mode="plan", metrics_enabled=False,
    )
    captured.clear()
    with tempfile.TemporaryDirectory() as home, mock.patch.object(
        pathlib.Path, "home", return_value=pathlib.Path(home),
    ):
        m.call_agent(agent, "msg", cfg, first_turn_for_agent=True)
    cmd = captured[-1]
    return cmd[cmd.index("--effort") + 1] if "--effort" in cmd else "(none)"


def main() -> int:
    m = _load_duet()

    captured: list[list[str]] = []
    opencode_major = 1

    def fake_run(cmd, **_kwargs):
        captured.append(list(cmd))
        if cmd[:3] == ["opencode", "debug", "config"]:
            if opencode_major == 1:
                return 0, '{"subagent_depth": 0}', ""
            return 0, '[{"info": {"experimental": {"subagent_depth": 0}, "permissions": [{"action": "subagent", "resource": "*", "effect": "deny"}]}}]', ""
        if cmd[0] == "agy":
            if cmd == ["agy", "--version"]:
                return 0, "1.5.24", ""
            name = cmd[cmd.index("--agent") + 1]
            conversation = "c0ffee00-1111-2222-3333-0123456789ab"
            events = [
                {"event": "init", "conversation_id": conversation,
                 "init": {"agent": name}},
                {"event": "result", "result": {
                    "status": "SUCCESS", "response": "ok", "conversation_id": conversation,
                }},
            ]
            return 0, "\n".join(json.dumps(event) for event in events), ""
        if "--version" in cmd:
            return 0, f"opencode v{opencode_major}.2.5", ""
        if cmd[0] == "claude":
            return (0, json.dumps({"result": "ok", "session_id": "s"}), "")
        if cmd[0] == "gemini":
            return (0, json.dumps({"response": "ok", "session_id": "g"}), "")
        if cmd[0] == "copilot":
            return (
                0,
                "\n".join([
                    json.dumps({"type": "assistant.message", "data": {"content": "ok"}}),
                    json.dumps({"type": "result", "sessionId": "cp"}),
                ]),
                "",
            )
        if cmd[0] == "opencode":
            return (
                0,
                "\n".join([
                    json.dumps({"type": "text", "sessionID": "ses_oc",
                                "part": {"type": "text", "text": "ok", "id": "p1"}}),
                    json.dumps({"type": "step_finish", "sessionID": "ses_oc",
                                "part": {"type": "step-finish"}}),
                ]),
                "",
            )
        return (0, "ok", "")

    m._run = fake_run  # type: ignore[attr-defined]

    a_cl = m.Agent(name="c", backend="claude", role="planner")
    a_cx = m.Agent(name="x", backend="codex", role="coder")
    a_gm = m.Agent(name="g", backend="gemini", role="coder")
    a_cp = m.Agent(name="p", backend="copilot", role="coder")
    a_oc = m.Agent(name="o", backend="opencode", role="coder", model="example/model")

    rows: list[tuple[str, str, str, str, str, str, str, bool, list[str]]] = []
    bad = 0

    for lvl in m.REASONING_LEVELS:
        captured.clear()
        m.call_claude(
            a_cl, "sys", "msg", pathlib.Path("."),
            "acceptEdits", 60, dry=False, reasoning=lvl,
        )
        claude_cmd = captured[-1]
        prefix = claude_cmd[claude_cmd.index("--append-system-prompt") + 1]
        effort = (
            claude_cmd[claude_cmd.index("--effort") + 1]
            if "--effort" in claude_cmd else "(none)"
        )

        captured.clear()
        m.call_codex(
            a_cx, "sys", "msg", pathlib.Path("."),
            "workspace-write", 60, dry=False, first_turn=True, reasoning=lvl,
        )
        codex_cmd = captured[-1]
        codex_arg = (
            codex_cmd[codex_cmd.index("-c") + 1]
            if "-c" in codex_cmd else "(none)"
        )

        captured.clear()
        m.call_gemini(
            a_gm, "sys", "msg", pathlib.Path("."),
            "acceptEdits", 60, dry=False, first_turn=True, reasoning=lvl,
        )
        gemini_cmd = captured[-1]
        gemini_prompt = gemini_cmd[gemini_cmd.index("-p") + 1]
        gemini_arg = (
            gemini_cmd[gemini_cmd.index("-c") + 1]
            if "-c" in gemini_cmd else "(none)"
        )

        captured.clear()
        m.call_copilot(
            a_cp, "sys", "msg", pathlib.Path("."),
            60, dry=False, first_turn=True, reasoning=lvl,
        )
        copilot_cmd = captured[-1]
        copilot_prompt = copilot_cmd[copilot_cmd.index("-p") + 1]
        copilot_effort = (
            copilot_cmd[copilot_cmd.index("--effort") + 1]
            if "--effort" in copilot_cmd else "(none)"
        )

        opencode_commands = {}
        for opencode_major in (1, 2):
            m._OPENCODE_CLI_MAJOR = None
            captured.clear()
            m.call_opencode(
                a_oc, "sys", "msg", pathlib.Path("."),
                60, dry=False, first_turn=True, reasoning=lvl,
            )
            opencode_commands[opencode_major] = captured[-1]

        unpinned = m.Agent(name="unpinned", backend="opencode", role="coder")
        cfg = m.DuetConfig(cwd=pathlib.Path("."), agents=[a_cl, unpinned], reasoning=lvl,
                           metrics_enabled=True)
        captured.clear()
        m.call_agent(unpinned, "msg", cfg, first_turn_for_agent=True)
        unpinned_cmd = captured[-1]

        want = EXPECTED[lvl]
        problems: list[str] = []
        nudged = lvl in {"high", "xhigh", "max"}
        expected_reasoning = (lvl if nudged else None, None, "prompt" if nudged else "native_default")
        observed_reasoning = tuple(unpinned.last_call_metrics[key] for key in (
            "reasoning_effective", "reasoning_backend_value", "reasoning_transport"))
        if ("-m" in unpinned_cmd or "--variant" in unpinned_cmd
                or observed_reasoning != expected_reasoning):
            problems.append("opencode v2 no-model reasoning command or metrics changed")
        if nudged and want["prefix_marker"] not in unpinned_cmd[-1][:60]:
            problems.append(f"opencode v2 no-model prompt missing {want['prefix_marker']!r}")
        if want["prefix_marker"] not in prefix[:30]:
            problems.append(f"claude prefix missing {want['prefix_marker']!r}")
        if effort != want["effort"]:
            problems.append(f"claude --effort {effort} (want {want['effort']})")
        if codex_arg != want["codex_arg"]:
            problems.append(f"codex -c {codex_arg} (want {want['codex_arg']})")
        if want["prefix_marker"] not in gemini_prompt[:60]:
            problems.append(f"gemini prefix missing {want['prefix_marker']!r}")
        if gemini_arg != want["gemini_arg"]:
            problems.append(f"gemini -c {gemini_arg} (want {want['gemini_arg']})")
        if want["prefix_marker"] not in copilot_prompt[:60]:
            problems.append(f"copilot prefix missing {want['prefix_marker']!r}")
        if copilot_effort != want["copilot_effort"]:
            problems.append(
                f"copilot --effort {copilot_effort} "
                f"(want {want['copilot_effort']})"
            )
        opencode_variants = []
        for major, cmd in opencode_commands.items():
            model = cmd[cmd.index("-m") + 1] if "-m" in cmd else ""
            if major == 1:
                variant = cmd[cmd.index("--variant") + 1] if "--variant" in cmd else "(none)"
                if model != "example/model" or "--standalone" in cmd or "--dir" not in cmd:
                    problems.append("opencode v1 model or directory flags changed")
            else:
                variant = model.partition("#")[2] or "(none)"
                if "--variant" in cmd or "--dir" in cmd or "--standalone" not in cmd:
                    problems.append("opencode v2 variant or directory flags changed")
            opencode_variants.append(variant)
            if want["prefix_marker"] not in cmd[-1][:60]:
                problems.append(f"opencode v{major} prefix missing {want['prefix_marker']!r}")
            if variant != want["opencode_variant"]:
                problems.append(f"opencode v{major} variant {variant} (want {want['opencode_variant']})")
        opencode_variant = "/".join(opencode_variants)

        rows.append((lvl, repr(prefix[:30]), effort, codex_arg,
                     copilot_effort, opencode_variant, gemini_arg,
                     not problems, problems))
        if problems:
            bad += 1

    # Pretty-print the table even on success — same shape as the original
    # one-liner so the smoke check is easy to eyeball.
    print(f"{'level':>8}  {'claude_prefix':35}  {'effort':6}  codex_arg                     copilot  opencode v1/v2   gemini_arg")
    print(f"{'-' * 8:>8}  {'-' * 35}  {'-' * 6}  {'-' * 30}  {'-' * 7}  {'-' * 15}  {'-' * 20}")
    for lvl, prefix_repr, effort, codex_arg, copilot_effort, opencode_variant, gemini_arg, ok, _ in rows:
        mark = "" if ok else "  ← mismatch"
        print(f"{lvl:>8}  {prefix_repr:35}  {effort:6}  "
              f"{codex_arg:30}  {copilot_effort:7}  {opencode_variant:15}  {gemini_arg}{mark}")

    if bad:
        print(f"\nFAIL: {bad} row(s) mismatch.", file=sys.stderr)
        for lvl, _, _, _, _, _, _, ok, problems in rows:
            if not ok:
                print(f"  {lvl}: {'; '.join(problems)}", file=sys.stderr)
        return 1
    print(f"\nOK: all {len(m.REASONING_LEVELS)} reasoning levels map to the expected backend args.")
    expected_agy = {
        None: "(none)", "low": "low", "medium": "medium", "high": "high",
        "xhigh": "xhigh", "max": "max",
    }
    for level, expected in expected_agy.items():
        observed = _agy_effort(m, captured, level)
        if observed != expected:
            print(f"FAIL: agy {level}: --effort {observed} (want {expected})", file=sys.stderr)
            return 1
    print("OK: agy uses native default effort or the requested level.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
