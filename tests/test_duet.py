"""Unit tests for duet.py pure functions.

These tests cover the correctness-critical helpers that `scripts/smoke.sh`
can't observe through exit codes alone: convergence detection, codex/copilot
session-id parsing, recap header parsing, file-path heuristics, reasoning
mappings, partner-spec parsing, markdown-fence sizing, age formatting, and
bounded agent-error transcript formatting, continuation-state validation, and
status fallbacks. Subprocess cases use local Python fixtures and temporary files.
The suite makes no model calls.

Run via:
    DUET_METRICS=0 python3 -m unittest discover -s tests
or (alongside the smoke suite):
    make test
"""
from __future__ import annotations

import contextlib
import dataclasses
import fcntl
import io
import json
import os
import pathlib
import pty
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

# Make `import duet` work without installing — duet.py lives in the repo
# root, this file in tests/.
_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT))

import duet  # noqa: E402  (import after sys.path tweak)


SENTINEL = duet.DEFAULT_SENTINEL  # "<<<LGTM>>>"


# ---------- _convergence_markers / convergence_proposed ----------


class TestConvergenceMarkers(unittest.TestCase):
    """`_convergence_markers(text, sentinel) -> (sentinel_seen, rationale_seen)`.

    `convergence_proposed` returns True iff both are True.
    """

    def assertConverged(self, text: str) -> None:
        self.assertTrue(duet.convergence_proposed(text, SENTINEL),
                        msg=f"expected converged for: {text!r}")

    def assertNotConverged(self, text: str) -> None:
        self.assertFalse(duet.convergence_proposed(text, SENTINEL),
                         msg=f"expected NOT converged for: {text!r}")

    def test_happy_path_rationale_then_sentinel(self) -> None:
        text = (
            "LGTM rationale: tests pass and the implementation is solid.\n"
            f"{SENTINEL}\n"
        )
        self.assertConverged(text)

    def test_rationale_alternate_label(self) -> None:
        # "Rationale:" without "LGTM" prefix is also accepted.
        text = (
            "Rationale: code is reviewed, tests cover the new path.\n"
            f"{SENTINEL}\n"
        )
        self.assertConverged(text)

    def test_rationale_with_bold_and_bullet(self) -> None:
        text = (
            "- **LGTM rationale**: behavior preserved, tests pass cleanly.\n"
            f"{SENTINEL}\n"
        )
        self.assertConverged(text)

    def test_bare_sentinel_does_not_converge(self) -> None:
        # No rationale → not converged. Pair-agreement is the contract.
        self.assertNotConverged(f"{SENTINEL}\n")

    def test_rationale_only_does_not_converge(self) -> None:
        # No sentinel → not converged.
        self.assertNotConverged(
            "LGTM rationale: everything looks good and tests pass.\n"
        )

    def test_short_rationale_does_not_converge(self) -> None:
        # Rationale shorter than CONVERGENCE_RATIONALE_MIN_CHARS (20) is
        # treated as missing.
        self.assertLess(len("ok done"), duet.CONVERGENCE_RATIONALE_MIN_CHARS)
        text = f"LGTM rationale: ok done\n{SENTINEL}\n"
        self.assertNotConverged(text)

    def test_sentinel_inside_backtick_fence_ignored(self) -> None:
        text = (
            "Working on it.\n"
            "```python\n"
            f"{SENTINEL}\n"
            "```\n"
            "LGTM rationale: not really, this was just an example block.\n"
        )
        # Sentinel is inside ``` fence, so sentinel_seen=False.
        self.assertNotConverged(text)

    def test_sentinel_inside_tilde_fence_ignored(self) -> None:
        text = (
            "Quoting the sentinel as text:\n"
            "~~~\n"
            f"{SENTINEL}\n"
            "~~~\n"
            "LGTM rationale: example shown above does not auto-converge.\n"
        )
        self.assertNotConverged(text)

    def test_outer_longer_fence_contains_inner_fence(self) -> None:
        # Outer ```` opens, inner ``` is content (length < outer), sentinel
        # in the middle stays inside the outer fence.
        text = (
            "````markdown\n"
            "Example reply:\n"
            "```\n"
            f"{SENTINEL}\n"
            "```\n"
            "````\n"
            "LGTM rationale: showing nested fence handling, not a real ack.\n"
        )
        self.assertNotConverged(text)

    def test_indented_sentinel_still_counts(self) -> None:
        # `^\s*<<<LGTM>>>\s*$` allows leading whitespace.
        text = (
            "LGTM rationale: tests pass, no findings remain unaddressed.\n"
            f"    {SENTINEL}\n"
        )
        self.assertConverged(text)

    def test_inline_quoted_sentinel_does_not_count(self) -> None:
        # Sentinel embedded in a sentence is not on its own line.
        text = (
            f"The sentinel is `{SENTINEL}`; we won't emit it yet.\n"
            "LGTM rationale: nope, more work to do before convergence.\n"
        )
        self.assertNotConverged(text)

    def test_multiline_rationale_reaches_min_chars(self) -> None:
        # First line is short on its own; continuation accumulates.
        text = (
            "LGTM rationale: short.\n"
            "Continuing the rationale across multiple lines now.\n"
            f"{SENTINEL}\n"
        )
        # Combined: "short. Continuing the rationale across multiple lines now."
        # → well above 20 chars.
        self.assertConverged(text)

    def test_paragraph_separated_rationale_accumulates(self) -> None:
        # A blank line between rationale lines must not stop collection: each
        # part is short on its own but accumulates past the min-chars threshold.
        # Agents routinely write rationale as separate paragraphs.
        text = (
            "LGTM rationale: first part.\n"
            "\n"
            "second part adds more.\n"
            f"{SENTINEL}\n"
        )
        self.assertLess(len("first part."), duet.CONVERGENCE_RATIONALE_MIN_CHARS)
        self.assertConverged(text)

    def test_multiple_sentinels_still_converge(self) -> None:
        # An agent that repeats the sentinel (for emphasis, or by accident)
        # after a valid rationale still converges — the first sentinel sets the
        # flag and extra ones are harmless.
        text = (
            "LGTM rationale: tests pass and the change is complete.\n"
            f"{SENTINEL}\n"
            "Thanks — shipping it.\n"
            f"{SENTINEL}\n"
        )
        self.assertConverged(text)

    def test_sentinel_before_rationale_does_not_converge(self) -> None:
        # Lines after the sentinel are ignored, so rationale appearing AFTER
        # the sentinel doesn't get collected. This matches the documented
        # ordering: rationale must be emitted before the sentinel.
        text = (
            f"{SENTINEL}\n"
            "LGTM rationale: tests pass and everything is fine here.\n"
        )
        self.assertNotConverged(text)

    def test_empty_text(self) -> None:
        self.assertNotConverged("")
        sentinel_seen, rationale_seen = duet._convergence_markers("", SENTINEL)
        self.assertFalse(sentinel_seen)
        self.assertFalse(rationale_seen)

    def test_markers_returns_components(self) -> None:
        # Verifies the tuple shape and component independence.
        s, r = duet._convergence_markers(f"{SENTINEL}\n", SENTINEL)
        self.assertEqual((s, r), (True, False))

        s, r = duet._convergence_markers(
            "LGTM rationale: long enough rationale to clear the threshold.\n",
            SENTINEL,
        )
        self.assertEqual((s, r), (False, True))


# ---------- verification helpers ----------


class TestVerifyHelpers(unittest.TestCase):
    def test_effective_verify_cwd_prefers_worktree(self) -> None:
        cfg = duet.DuetConfig(
            cwd=pathlib.Path("/host"),
            agents=[
                duet.Agent(name="a", backend="claude"),
                duet.Agent(name="b", backend="codex"),
            ],
        )
        self.assertEqual(
            duet.effective_verify_cwd(cfg, pathlib.Path("/host/runs/1/wt")),
            pathlib.Path("/host/runs/1/wt"),
        )

    def test_effective_verify_cwd_falls_back_to_cfg_cwd(self) -> None:
        cfg = duet.DuetConfig(
            cwd=pathlib.Path("/host"),
            agents=[
                duet.Agent(name="a", backend="claude"),
                duet.Agent(name="b", backend="codex"),
            ],
        )
        self.assertEqual(duet.effective_verify_cwd(cfg, None), pathlib.Path("/host"))

    def test_tail_text_caps_from_the_end(self) -> None:
        text = "a" * (duet.VERIFY_OUTPUT_TAIL_CHARS + 25) + "TAIL"
        out = duet._tail_text(text)
        self.assertIn("output truncated", out)
        self.assertTrue(out.endswith("TAIL"))
        self.assertNotIn("a" * (duet.VERIFY_OUTPUT_TAIL_CHARS + 1), out)

    def test_failure_block_includes_metadata_and_tails(self) -> None:
        result = duet.VerifyResult(
            ok=False,
            cmd="make test",
            cwd=pathlib.Path("/repo/wt"),
            exit_code=2,
            stdout_tail="stdout tail",
            stderr_tail="stderr tail",
            log_path=pathlib.Path("/repo/runs/1/turn-01-verify.log"),
        )
        block = duet.format_verify_failure_block(result)
        self.assertIn("[duet verify failed]", block)
        self.assertIn("command: make test", block)
        self.assertIn("cwd: /repo/wt", block)
        self.assertIn("exit_code: 2", block)
        self.assertIn("stdout tail", block)
        self.assertIn("stderr tail", block)
        self.assertIn("[/duet verify failed]", block)


# ---------- agent finish reasons ----------


class TestAgentFailureTranscript(unittest.TestCase):
    def test_small_error_is_preserved_with_stderr_link(self) -> None:
        log_path = pathlib.Path("/repo/runs/1/turn-01-codex.stderr.log")
        block = duet.format_agent_error_for_transcript(
            RuntimeError("backend failed"), log_path
        )

        self.assertIn("[duet] error: backend failed", block)
        self.assertIn(f"[duet] stderr log: {log_path}", block)
        self.assertNotIn("characters omitted", block)

    def test_large_error_keeps_head_and_tail_with_omitted_count(self) -> None:
        text = "HEAD-" + ("x" * 2000) + "-TAIL"
        excerpt = duet._bounded_agent_error_excerpt(text, max_chars=240)

        self.assertLessEqual(len(excerpt), 240)
        self.assertTrue(excerpt.startswith("HEAD-"))
        self.assertTrue(excerpt.endswith("-TAIL"))
        match = re.search(r"(\d+) characters omitted", excerpt)
        self.assertIsNotNone(match)
        self.assertGreater(int(match.group(1)), 0)
        self.assertNotIn("x" * 500, excerpt)


class TestAgentFinishReasons(unittest.TestCase):
    def test_claude_call_uses_default_sonnet_model(self) -> None:
        calls = []

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            return 0, '{"result":"ok","session_id":"claude-sid"}', ""

        agent = duet.Agent(name="claude-lead", backend="claude", role="planner")
        with mock.patch.object(duet, "_run", fake_run):
            duet.call_claude(
                agent, "sys", "msg", _ROOT, "acceptEdits", 60, dry=False,
            )

        command = calls[-1]
        self.assertIn("--model", command)
        self.assertEqual(command[command.index("--model") + 1], "sonnet")

    def test_claude_message_goes_on_stdin_not_in_argv(self) -> None:
        message = "- a reply that starts with a list item"
        for sid in (None, "claude-sid"):
            with self.subTest(sid=sid):
                calls = []

                def fake_run(cmd, **kwargs):
                    calls.append((cmd, kwargs))
                    return 0, '{"result":"ok","session_id":"claude-sid"}', ""

                agent = duet.Agent(name="claude-lead", backend="claude",
                                   role="planner", session_id=sid)
                with mock.patch.object(duet, "_run", fake_run):
                    duet.call_claude(
                        agent, "sys", message, _ROOT, "acceptEdits", 60, dry=False,
                    )

                command, kwargs = calls[-1]
                self.assertNotIn(message, command)
                self.assertEqual(kwargs["stdin"], message)
                self.assertEqual("--resume" in command, sid is not None)

    def test_claude_rejects_failed_and_invalid_json_envelopes(self) -> None:
        for payload in (
            {"is_error": True, "result": "failed", "session_id": "foreign-session"},
            {"is_error": "true", "result": "ok", "session_id": "foreign-session"},
            {"session_id": "foreign-session"},
            {"result": [], "session_id": "foreign-session"},
            [],
        ):
            with self.subTest(payload=payload):
                agent = duet.Agent("claude", "claude", "reviewer", session_id="saved-session")
                peer = duet.Agent("peer", "codex", "coder")
                cfg = duet.DuetConfig(cwd=_ROOT, agents=[agent, peer], metrics_enabled=False)
                with mock.patch.object(duet, "_run", return_value=(0, json.dumps(payload), "")):
                    with self.assertRaises(duet.AgentRunError) as error:
                        duet.call_agent(agent, "hello", cfg, first_turn_for_agent=False)
                self.assertEqual(error.exception.finished_reason, duet.FINISHED_AGENT_ERROR)
                self.assertEqual(agent.session_id, "saved-session")
                self.assertIsNone(agent.last_tool_denials)

    def test_claude_large_role_prompt_stays_in_system_channel(self) -> None:
        agent = duet.Agent("claude", "claude", "reviewer", session_id="saved-session")
        system = "α" * (200 * 1024)
        message = "- message"
        observed = {}

        def fake_run(cmd, **kwargs):
            path = pathlib.Path(cmd[cmd.index("--append-system-prompt-file") + 1])
            observed["path"] = path
            self.assertEqual(path.read_text(encoding="utf-8"), system)
            self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
            self.assertNotIn("--append-system-prompt", cmd)
            self.assertEqual(cmd[cmd.index("--resume") + 1], "saved-session")
            self.assertEqual(cmd[cmd.index("--permission-mode") + 1], "plan")
            self.assertEqual(kwargs["stdin"], message)
            return 0, '{"result":"ok","session_id":"new-session"}', ""

        with mock.patch.object(duet, "_run", side_effect=fake_run):
            output = duet.call_claude(agent, system, message, _ROOT, "plan", 5, False)
        self.assertEqual(output, ("ok", "new-session"))
        self.assertFalse(observed["path"].exists())
        self.assertEqual(agent.last_call_metrics["prompt_transport"], "system_file_and_message")

    def test_large_combined_prompts_use_native_stdin(self) -> None:
        message = "α" * (200 * 1024) + "\nfinal line"
        full_prompt = f"=== ROLE ===\nsystem\n\n=== MESSAGE FROM PARTNER ===\n{message}"
        codex_session = "019e16c2-635e-7802-83e8-400e93533d2f"
        cases = (
            ("codex", None, None, ("exec",), ("-",), {"--sandbox": "read-only"}),
            ("codex", codex_session, None, ("exec", "resume", codex_session), ("-",),
             {"-c": 'sandbox_mode="read-only"'}),
            ("codex", "codex-current", None, ("exec", "resume", "--last"), ("-",),
             {"-c": 'sandbox_mode="read-only"'}),
            ("gemini", "gemini-session", None, (), (),
             {"-p": "", "--resume": "gemini-session", "--approval-mode": "plan"}),
            ("copilot", "copilot-session", None, (), (), {}),
            ("opencode", "opencode-session", 1, ("run",), (), {"-s": "opencode-session", "--dir": str(_ROOT)}),
            ("opencode", "opencode-session", 2, ("run",), (), {"-s": "opencode-session"}),
        )
        for backend, session, major, prefix, suffix, expected in cases:
            with self.subTest(backend=backend, session=session, major=major):
                agent = duet.Agent(backend, backend, "reviewer", session_id=session)
                cases_reply = {
                    "codex": "ok",
                    "gemini": '{"response":"ok","session_id":"gemini-session"}',
                    "copilot": '{"type":"assistant.message","data":{"content":"ok"}}\n'
                               '{"type":"result","sessionId":"copilot-session"}',
                    "opencode": '{"type":"text","sessionID":"opencode-session",'
                                '"part":{"type":"text","text":"ok","id":"p1"}}',
                }
                cfg = duet.DuetConfig(cwd=_ROOT, agents=[agent, duet.Agent("peer", "claude")],
                                      permission_mode="plan", sandbox="read-only")
                with mock.patch.object(duet, "_OPENCODE_CLI_MAJOR", major), \
                        mock.patch.object(duet, "_agent_run", return_value=(0, cases_reply[backend], "")) as run:
                    output, _ = duet.backend_adapter(backend).call(
                        agent, "system", message, cfg, session is None, None, None, None)
                self.assertEqual(output, "ok")
                cmd = run.call_args.args[0]
                self.assertEqual(cmd[:1 + len(prefix)], [backend, *prefix])
                if suffix:
                    self.assertEqual(cmd[-len(suffix):], list(suffix))
                for flag, value in expected.items():
                    self.assertIn((flag, value), zip(cmd, cmd[1:]))
                self.assertNotIn(full_prompt, cmd)
                if backend == "copilot":
                    self.assertNotIn("-p", cmd)
                    self.assertIn("--resume=copilot-session", cmd)
                    self.assertIn("--allow-all-tools", cmd)
                if backend == "opencode":
                    self.assertEqual("--standalone" in cmd, major == 2)
                    self.assertIn("--auto", cmd)
                self.assertEqual(run.call_args.kwargs["stdin"], full_prompt)
                self.assertEqual(agent.last_call_metrics["prompt_transport"], "combined_stdin")

    def test_codex_rc_124_maps_to_timeout(self) -> None:
        def fake_run(cmd, **kwargs):
            return 124, "", "[duet] TIMEOUT after 1s"

        agent = duet.Agent(name="codex-partner", backend="codex", role="coder")
        with mock.patch.object(duet, "_run", fake_run):
            with self.assertRaises(duet.AgentRunError) as ctx:
                duet.call_codex(
                    agent, "sys", "msg", _ROOT, "workspace-write", 1,
                    dry=False, first_turn=True,
                )

        self.assertEqual(ctx.exception.finished_reason, duet.FINISHED_TIMEOUT)
        self.assertIn("codex exited 124", str(ctx.exception))

    def test_subprocess_timeout_exception_maps_to_timeout(self) -> None:
        def fake_run(cmd, **kwargs):
            raise subprocess.TimeoutExpired(cmd, 1)

        agent = duet.Agent(name="claude-lead", backend="claude", role="planner")
        with mock.patch.object(duet, "_run", fake_run):
            with self.assertRaises(duet.AgentRunError) as ctx:
                duet.call_claude(
                    agent, "sys", "msg", _ROOT, "acceptEdits", 1,
                    dry=False,
                )

        self.assertEqual(ctx.exception.finished_reason, duet.FINISHED_TIMEOUT)
        self.assertIn("claude timed out", str(ctx.exception))

    def test_nonzero_agent_exit_maps_to_agent_error(self) -> None:
        def fake_run(cmd, **kwargs):
            return 2, "", "backend failed"

        agent = duet.Agent(name="claude-lead", backend="claude", role="planner")
        with mock.patch.object(duet, "_run", fake_run):
            with self.assertRaises(duet.AgentRunError) as ctx:
                duet.call_claude(
                    agent, "sys", "msg", _ROOT, "acceptEdits", 60,
                    dry=False,
                )

        self.assertEqual(ctx.exception.finished_reason, duet.FINISHED_AGENT_ERROR)
        self.assertIn("backend failed", str(ctx.exception))

    def test_malformed_claude_json_maps_to_agent_error(self) -> None:
        def fake_run(cmd, **kwargs):
            return 0, "not json", ""

        agent = duet.Agent(name="claude-lead", backend="claude", role="planner")
        with mock.patch.object(duet, "_run", fake_run):
            with self.assertRaises(duet.AgentRunError) as ctx:
                duet.call_claude(
                    agent, "sys", "msg", _ROOT, "acceptEdits", 60,
                    dry=False,
                )

        self.assertEqual(ctx.exception.finished_reason, duet.FINISHED_AGENT_ERROR)
        self.assertIn("malformed JSON", str(ctx.exception))

    def test_gemini_missing_session_id_maps_to_agent_error(self) -> None:
        def fake_run(cmd, **kwargs):
            return 0, '{"response":"ok"}', ""

        agent = duet.Agent(name="gemini-partner", backend="gemini", role="coder")
        with mock.patch.object(duet, "_run", fake_run):
            with self.assertRaises(duet.AgentRunError) as ctx:
                duet.call_gemini(
                    agent, "sys", "msg", _ROOT, "acceptEdits", 60,
                    dry=False, first_turn=True,
                )

        self.assertEqual(ctx.exception.finished_reason, duet.FINISHED_AGENT_ERROR)
        self.assertIn("session_id", str(ctx.exception))

    def test_gemini_error_payload_precedes_missing_session_id(self) -> None:
        def fake_run(cmd, **kwargs):
            return 0, '{"error":"auth failed"}', ""

        agent = duet.Agent(name="gemini-partner", backend="gemini", role="coder")
        with mock.patch.object(duet, "_run", fake_run):
            with self.assertRaises(duet.AgentRunError) as ctx:
                duet.call_gemini(
                    agent, "sys", "msg", _ROOT, "acceptEdits", 60,
                    dry=False, first_turn=True,
                )

        self.assertEqual(ctx.exception.finished_reason, duet.FINISHED_AGENT_ERROR)
        self.assertIn("gemini returned error: auth failed", str(ctx.exception))
        self.assertNotIn("session_id", str(ctx.exception))

    def test_malformed_gemini_json_maps_to_agent_error(self) -> None:
        def fake_run(cmd, **kwargs):
            return 0, "not json", ""

        agent = duet.Agent(name="gemini-partner", backend="gemini", role="coder")
        with mock.patch.object(duet, "_run", fake_run):
            with self.assertRaises(duet.AgentRunError) as ctx:
                duet.call_gemini(
                    agent, "sys", "msg", _ROOT, "acceptEdits", 60,
                    dry=False, first_turn=True,
                )

        self.assertEqual(ctx.exception.finished_reason, duet.FINISHED_AGENT_ERROR)
        self.assertIn("malformed JSON", str(ctx.exception))

    def test_copilot_missing_session_id_maps_to_agent_error(self) -> None:
        def fake_run(cmd, **kwargs):
            return (
                0,
                '{"type":"assistant.message","data":{"content":"ok"}}\n',
                "",
            )

        agent = duet.Agent(name="copilot-partner", backend="copilot", role="coder")
        with mock.patch.object(duet, "_run", fake_run):
            with self.assertRaises(duet.AgentRunError) as ctx:
                duet.call_copilot(
                    agent, "sys", "msg", _ROOT, 60,
                    dry=False, first_turn=True,
                )

        self.assertEqual(ctx.exception.finished_reason, duet.FINISHED_AGENT_ERROR)
        self.assertIn("sessionId", str(ctx.exception))

    def test_malformed_copilot_jsonl_maps_to_agent_error(self) -> None:
        def fake_run(cmd, **kwargs):
            return 0, "not json\n", ""

        agent = duet.Agent(name="copilot-partner", backend="copilot", role="coder")
        with mock.patch.object(duet, "_run", fake_run):
            with self.assertRaises(duet.AgentRunError) as ctx:
                duet.call_copilot(
                    agent, "sys", "msg", _ROOT, 60,
                    dry=False, first_turn=True,
                )

        self.assertEqual(ctx.exception.finished_reason, duet.FINISHED_AGENT_ERROR)
        self.assertIn("malformed JSONL", str(ctx.exception))

    def test_copilot_result_exit_code_maps_to_agent_error(self) -> None:
        def fake_run(cmd, **kwargs):
            return (
                0,
                "\n".join([
                    '{"type":"assistant.message","data":{"content":"failed"}}',
                    '{"type":"result","sessionId":"sid","exitCode":2}',
                ]),
                "",
            )

        agent = duet.Agent(name="copilot-partner", backend="copilot", role="coder")
        with mock.patch.object(duet, "_run", fake_run):
            with self.assertRaises(duet.AgentRunError) as ctx:
                duet.call_copilot(
                    agent, "sys", "msg", _ROOT, 60,
                    dry=False, first_turn=True,
                )

        self.assertEqual(ctx.exception.finished_reason, duet.FINISHED_AGENT_ERROR)
        self.assertIn("exitCode=2", str(ctx.exception))

    def test_copilot_rc_124_maps_to_timeout(self) -> None:
        def fake_run(cmd, **kwargs):
            return 124, "", "[duet] TIMEOUT after 1s"

        agent = duet.Agent(name="copilot-partner", backend="copilot", role="coder")
        with mock.patch.object(duet, "_run", fake_run):
            with self.assertRaises(duet.AgentRunError) as ctx:
                duet.call_copilot(
                    agent, "sys", "msg", _ROOT, 1,
                    dry=False, first_turn=True,
                )

        self.assertEqual(ctx.exception.finished_reason, duet.FINISHED_TIMEOUT)
        self.assertIn("copilot exited 124", str(ctx.exception))

    def test_copilot_nonzero_rc_maps_to_agent_error(self) -> None:
        def fake_run(cmd, **kwargs):
            return 2, "", "backend failed"

        agent = duet.Agent(name="copilot-partner", backend="copilot", role="coder")
        with mock.patch.object(duet, "_run", fake_run):
            with self.assertRaises(duet.AgentRunError) as ctx:
                duet.call_copilot(
                    agent, "sys", "msg", _ROOT, 60,
                    dry=False, first_turn=True,
                )

        self.assertEqual(ctx.exception.finished_reason, duet.FINISHED_AGENT_ERROR)
        self.assertIn("copilot exited 2", str(ctx.exception))

    def test_opencode_error_event_maps_to_agent_error(self) -> None:
        # `opencode run` exits 0 on a model error, so call_opencode must catch
        # the error event in the JSONL stream and not forward a broken reply.
        # The parser is version-agnostic; this v1 payload shape still parses.
        def fake_run(cmd, **kwargs):
            if cmd[:3] == ["opencode", "debug", "config"]:
                return 0, '[{"info": {"experimental": {"subagent_depth": 0}, "permissions": [{"action": "subagent", "resource": "*", "effect": "deny"}]}}]', ""
            if "--version" in cmd:
                return 0, "opencode v2.2.5", ""
            return (
                0,
                '{"type":"error","sessionID":"ses_x","error":{"data":{"message":"boom"}}}',
                "",
            )

        agent = duet.Agent(name="opencode-partner", backend="opencode", role="coder")
        with mock.patch.object(duet, "_run", fake_run):
            with self.assertRaises(duet.AgentRunError) as ctx:
                duet.call_opencode(
                    agent, "sys", "msg", _ROOT, 60,
                    dry=False, first_turn=True,
                )

        self.assertEqual(ctx.exception.finished_reason, duet.FINISHED_AGENT_ERROR)
        self.assertIn("boom", str(ctx.exception))

    def test_opencode_missing_session_id_maps_to_agent_error(self) -> None:
        def fake_run(cmd, **kwargs):
            if cmd[:3] == ["opencode", "debug", "config"]:
                return 0, '[{"info": {"experimental": {"subagent_depth": 0}, "permissions": [{"action": "subagent", "resource": "*", "effect": "deny"}]}}]', ""
            if "--version" in cmd:
                return 0, "opencode v2.2.5", ""
            return (
                0,
                '{"type":"text","part":{"type":"text","text":"ok","id":"p1"}}',
                "",
            )

        agent = duet.Agent(name="opencode-partner", backend="opencode", role="coder")
        with mock.patch.object(duet, "_run", fake_run):
            with self.assertRaises(duet.AgentRunError) as ctx:
                duet.call_opencode(
                    agent, "sys", "msg", _ROOT, 60,
                    dry=False, first_turn=True,
                )

        self.assertEqual(ctx.exception.finished_reason, duet.FINISHED_AGENT_ERROR)
        self.assertIn("sessionID", str(ctx.exception))

    def test_opencode_rc_124_maps_to_timeout(self) -> None:
        def fake_run(cmd, **kwargs):
            if cmd[:3] == ["opencode", "debug", "config"]:
                return 0, '[{"info": {"experimental": {"subagent_depth": 0}, "permissions": [{"action": "subagent", "resource": "*", "effect": "deny"}]}}]', ""
            if "--version" in cmd:
                return 0, "opencode v2.2.5", ""
            return 124, "", "[duet] TIMEOUT after 1s"

        agent = duet.Agent(name="opencode-partner", backend="opencode", role="coder")
        with mock.patch.object(duet, "_run", fake_run):
            with self.assertRaises(duet.AgentRunError) as ctx:
                duet.call_opencode(
                    agent, "sys", "msg", _ROOT, 1,
                    dry=False, first_turn=True,
                )

        self.assertEqual(ctx.exception.finished_reason, duet.FINISHED_TIMEOUT)
        self.assertIn("opencode exited 124", str(ctx.exception))

    def test_opencode_error_event_precedes_missing_session_id(self) -> None:
        # An error event with no sessionID must surface the error text, not the
        # generic missing-sessionID message — locks the check ordering in
        # call_opencode (mirrors the Gemini precedence test).
        def fake_run(cmd, **kwargs):
            if cmd[:3] == ["opencode", "debug", "config"]:
                return 0, '[{"info": {"experimental": {"subagent_depth": 0}, "permissions": [{"action": "subagent", "resource": "*", "effect": "deny"}]}}]', ""
            if "--version" in cmd:
                return 0, "opencode v2.2.5", ""
            return (
                0,
                '{"type":"error","error":{"data":{"message":"boom"}}}',
                "",
            )

        agent = duet.Agent(name="opencode-partner", backend="opencode", role="coder")
        with mock.patch.object(duet, "_run", fake_run):
            with self.assertRaises(duet.AgentRunError) as ctx:
                duet.call_opencode(
                    agent, "sys", "msg", _ROOT, 60,
                    dry=False, first_turn=True,
                )

        self.assertEqual(ctx.exception.finished_reason, duet.FINISHED_AGENT_ERROR)
        self.assertIn("boom", str(ctx.exception))
        self.assertNotIn("sessionID", str(ctx.exception))

    def test_opencode_command_construction_and_resume(self) -> None:
        # Capture the constructed argv to pin the flags the reasoning-check and
        # dry-run exit codes can't see: the `-s` resume flag, whose silent loss
        # would orphan multi-turn memory while still returning rc=0, and the
        # `-m provider/model` form OpenCode requires for model selection.
        captured: list[list[str]] = []

        def fake_run(cmd, **kwargs):
            captured.append(list(cmd))
            if cmd[:3] == ["opencode", "debug", "config"]:
                return 0, '[{"info": {"experimental": {"subagent_depth": 0}, "permissions": [{"action": "subagent", "resource": "*", "effect": "deny"}]}}]', ""
            if "--version" in cmd:
                return 0, "opencode v2.2.5", ""
            return (
                0,
                '{"type":"text","sessionID":"ses_new","part":{"type":"text","text":"ok","id":"p1"}}',
                "",
            )

        agent = duet.Agent(
            name="opencode-partner",
            backend="opencode",
            role="coder",
            model="anthropic/claude-sonnet-4-6",
            extra_args=["--agent", "build"],
        )
        with mock.patch.object(duet, "_run", fake_run):
            # First turn: no session_id yet.
            duet.call_opencode(agent, "sys", "msg", _ROOT, 60,
                               dry=False, first_turn=True)
            first = captured[-1]
            self.assertEqual(first[:2], ["opencode", "run"])
            self.assertIn("--format", first)
            self.assertEqual(first[first.index("--format") + 1], "json")
            self.assertIn("--standalone", first)
            self.assertNotIn("--dir", first)
            self.assertIn("--auto", first)
            self.assertNotIn("--dangerously-skip-permissions", first)
            self.assertIn("-m", first)
            self.assertEqual(first[first.index("-m") + 1], "anthropic/claude-sonnet-4-6")
            self.assertNotIn("--variant", first)
            self.assertNotIn("-s", first)  # nothing to resume on turn 1
            # The prompt is the trailing positional arg (options come first).
            self.assertIn("=== MESSAGE FROM PARTNER ===", first[-1])
            self.assertTrue(first[-1].rstrip().endswith("msg"))

            # v2 joins the reasoning variant onto the model reference.
            duet.call_opencode(agent, "sys", "msg", _ROOT, 60,
                               dry=False, first_turn=True, reasoning="max")
            reasoned = captured[-1]
            self.assertIn("-m", reasoned)
            self.assertEqual(reasoned[reasoned.index("-m") + 1],
                             "anthropic/claude-sonnet-4-6#max")
            self.assertNotIn("--variant", reasoned)
            self.assertIn("ultrathink", reasoned[-1])

            # Second turn: resume by the parsed session id.
            agent.session_id = "ses_prev"
            duet.call_opencode(agent, "sys", "msg2", _ROOT, 60,
                               dry=False, first_turn=False)
            second = captured[-1]
            self.assertIn("-s", second)
            self.assertEqual(second[second.index("-s") + 1], "ses_prev")

        for command in (first, reasoned, second):
            self.assertIn(("--agent", "build"), zip(command, command[1:]))
            self.assertNotIn("--sandbox", command)
            self.assertNotIn("--permission-mode", command)

    def test_opencode_v2_error_payload_maps_to_agent_error(self) -> None:
        # v2 puts the human cause directly in error.message (no data wrapper).
        def fake_run(cmd, **kwargs):
            if cmd[:3] == ["opencode", "debug", "config"]:
                return 0, '[{"info": {"experimental": {"subagent_depth": 0}, "permissions": [{"action": "subagent", "resource": "*", "effect": "deny"}]}}]', ""
            if "--version" in cmd:
                return 0, "opencode v2.2.5", ""
            return (
                0,
                '{"type":"error","sessionID":"ses_x","error":{"type":"provider.no-route",'
                '"message":"Model unavailable: x/y"}}',
                "",
            )

        agent = duet.Agent(name="opencode-partner", backend="opencode", role="coder")
        with mock.patch.object(duet, "_run", fake_run):
            with self.assertRaises(duet.AgentRunError) as ctx:
                duet.call_opencode(
                    agent, "sys", "msg", _ROOT, 60,
                    dry=False, first_turn=True,
                )

        self.assertEqual(ctx.exception.finished_reason, duet.FINISHED_AGENT_ERROR)
        self.assertIn("Model unavailable: x/y", str(ctx.exception))

    def test_opencode_v1_command_construction(self) -> None:
        # Legacy v1 keeps the separate --dir/--variant flags and the resolved
        # debug-config object probe; that CLI has no --standalone.
        captured: list[list[str]] = []

        def fake_run(cmd, **kwargs):
            captured.append(list(cmd))
            if cmd[:3] == ["opencode", "debug", "config"]:
                return 0, '{"subagent_depth": 0}', ""
            if "--version" in cmd:
                return 0, "opencode 1.2.3", ""
            return (
                0,
                '{"type":"text","sessionID":"ses_new","part":{"type":"text","text":"ok","id":"p1"}}',
                "",
            )

        agent = duet.Agent(
            name="opencode-partner",
            backend="opencode",
            role="coder",
            model="anthropic/claude-sonnet-4-6",
        )
        with mock.patch.object(duet, "_run", fake_run), \
                mock.patch.object(duet, "_OPENCODE_CLI_MAJOR", None):
            duet.call_opencode(agent, "sys", "msg", _ROOT, 60,
                               dry=False, first_turn=True, reasoning="max")
            first = captured[-1]
            self.assertIn("--dir", first)
            self.assertNotIn("--standalone", first)
            self.assertIn("--variant", first)
            self.assertEqual(first[first.index("--variant") + 1], "max")
            self.assertEqual(first[first.index("-m") + 1], "anthropic/claude-sonnet-4-6")

    def test_opencode_cli_major_detection_fails_closed_and_caches(self) -> None:
        # A failing, empty, or undotted version probe refuses to guess a
        # generation, and a parsed major is cached for the process lifetime.
        for rc, out in ((1, "error output"), (0, ""), (0, "opencode beta 3")):
            with self.subTest(rc=rc, out=out), \
                    mock.patch.object(duet, "_OPENCODE_CLI_MAJOR", None), \
                    mock.patch.object(duet, "_run", return_value=(rc, out, "")):
                with self.assertRaises(ValueError):
                    duet.opencode_cli_major()
        with mock.patch.object(duet, "_OPENCODE_CLI_MAJOR", None), \
                mock.patch.object(duet, "_run", return_value=(0, "opencode v2.2.5", "")) as run:
            self.assertEqual(duet.opencode_cli_major(), 2)
            self.assertEqual(duet.opencode_cli_major(), 2)  # cached: no second probe
            self.assertEqual(run.call_count, 1)

    def test_opencode_model_rejects_variant_suffix(self) -> None:
        # duet owns the v2 model#variant suffix, so a user-supplied fragment
        # fails config validation on the repo's clean error path (not a raw
        # construction traceback) for CLI, YAML, and --continue alike.
        agent = duet.Agent(name="oc", backend="opencode", role="coder",
                           model="zai-coding-plan/glm-5.3-flash#low")
        cfg = duet.DuetConfig(cwd=pathlib.Path("."),
                              agents=[agent, duet.Agent("other", "codex")])
        with self.assertRaises(SystemExit) as ctx:
            duet.validate_config(cfg)
        self.assertIn("'#variant'", str(ctx.exception))
        good = duet.Agent(name="oc", backend="opencode", role="coder",
                          model="zai-coding-plan/glm-5.3-flash")
        duet.validate_config(duet.DuetConfig(
            cwd=pathlib.Path("."), agents=[good, duet.Agent("other", "codex")]))

    def test_opencode_v2_type_only_error_payload_maps_to_agent_error(self) -> None:
        # Some v2 error events carry only the class name; surface it verbatim.
        def fake_run(cmd, **kwargs):
            if cmd[:3] == ["opencode", "debug", "config"]:
                return 0, '[{"info": {"experimental": {"subagent_depth": 0}, "permissions": [{"action": "subagent", "resource": "*", "effect": "deny"}]}}]', ""
            if "--version" in cmd:
                return 0, "opencode v2.2.5", ""
            return (
                0,
                '{"type":"error","sessionID":"ses_x","error":{"type":"provider.no-route"}}',
                "",
            )

        agent = duet.Agent(name="opencode-partner", backend="opencode", role="coder")
        with mock.patch.object(duet, "_run", fake_run):
            with self.assertRaises(duet.AgentRunError) as ctx:
                duet.call_opencode(
                    agent, "sys", "msg", _ROOT, 60,
                    dry=False, first_turn=True,
                )

        self.assertEqual(ctx.exception.finished_reason, duet.FINISHED_AGENT_ERROR)
        self.assertIn("provider.no-route", str(ctx.exception))

    def test_opencode_v2_worktree_default_moves_outside_the_repo(self) -> None:
        cfg = duet.DuetConfig(
            cwd=pathlib.Path("/repo/nested"),
            agents=[duet.Agent("lead", "opencode", role="reviewer"),
                    duet.Agent("partner", "opencode", role="coder")],
        )
        run_dir = pathlib.Path("/repo/runs/r1")
        with mock.patch.object(duet, "_OPENCODE_CLI_MAJOR", 2), \
                mock.patch.object(duet, "_git_repository_paths", side_effect=lambda path: {"root": path.parent}):
            self.assertEqual(
                duet._worktree_dest(cfg, "opencode", "r1", run_dir),
                pathlib.Path.home() / ".duet" / "worktrees" / duet._cwd_slug(cfg.cwd.parent) / "r1",
            )
            first = duet._worktree_dest(cfg, "opencode", "r1", run_dir)
            cfg.cwd = pathlib.Path("/other-repo/nested")
            self.assertNotEqual(first, duet._worktree_dest(cfg, "opencode", "r1", run_dir))
            cfg.worktree_root = pathlib.Path("/tmp/roots")
            self.assertEqual(duet._worktree_dest(cfg, "opencode", "r1", run_dir),
                             pathlib.Path("/tmp/roots/r1"))
        with mock.patch.object(duet, "_OPENCODE_CLI_MAJOR", 1):
            cfg.worktree_root = None
            self.assertEqual(duet._worktree_dest(cfg, "opencode", "r1", run_dir),
                             run_dir / "wt")
        self.assertEqual(duet._worktree_dest(cfg, "codex", "r1", run_dir), run_dir / "wt")



# ---------- _parse_codex_session_id ----------


class TestParseCodexSessionId(unittest.TestCase):
    UUID = "12345678-1234-1234-1234-123456789abc"

    def test_empty_returns_none(self) -> None:
        self.assertIsNone(duet._parse_codex_session_id(""))
        self.assertIsNone(duet._parse_codex_session_id("\n"))

    def test_basic_session_id_label(self) -> None:
        self.assertEqual(
            duet._parse_codex_session_id(f"session id: {self.UUID}\n"),
            self.UUID,
        )

    def test_session_id_underscore_equals(self) -> None:
        self.assertEqual(
            duet._parse_codex_session_id(f"session_id={self.UUID}"),
            self.UUID,
        )

    def test_session_id_hyphen(self) -> None:
        self.assertEqual(
            duet._parse_codex_session_id(f"session-id: {self.UUID}"),
            self.UUID,
        )

    def test_session_id_no_separator(self) -> None:
        # `session[ _-]?id` allows the separator char to be absent.
        self.assertEqual(
            duet._parse_codex_session_id(f"sessionid: {self.UUID}"),
            self.UUID,
        )

    def test_case_insensitive_label_lowercases_uuid(self) -> None:
        upper_uuid = self.UUID.upper()
        result = duet._parse_codex_session_id(f"Session ID: {upper_uuid}")
        self.assertEqual(result, self.UUID)  # lowercased

    def test_stray_uuid_without_label_rejected(self) -> None:
        # Naked UUID in a traceback or path must not be picked up.
        self.assertIsNone(
            duet._parse_codex_session_id(f"see {self.UUID} for details")
        )

    def test_inline_session_id_label_rejected(self) -> None:
        self.assertIsNone(
            duet._parse_codex_session_id(f"trace: session id: {self.UUID}\n")
        )

    def test_first_line_start_match_wins(self) -> None:
        first = "11111111-1111-1111-1111-111111111111"
        second = "22222222-2222-2222-2222-222222222222"
        stderr = (
            f"session id: {first}\n"
            "...\n"
            f"session id: {second}\n"
        )
        self.assertEqual(duet._parse_codex_session_id(stderr), first)

    def test_existing_uuid_pin_not_replaced_by_different_parse(self) -> None:
        existing = "11111111-1111-1111-1111-111111111111"
        parsed = "22222222-2222-2222-2222-222222222222"
        agent = duet.Agent(
            name="codex-partner",
            backend="codex",
            role="coder",
            session_id=existing,
        )
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(duet._resolve_codex_session_pin(agent, parsed), existing)

    def test_uuid_re_pattern_round_trip(self) -> None:
        # Sanity: _CODEX_UUID_RE matches a parsed UUID; rejects the
        # "codex-current" sentinel that legacy continue-mode plants.
        self.assertIsNotNone(duet._CODEX_UUID_RE.match(self.UUID))
        self.assertIsNone(duet._CODEX_UUID_RE.match("codex-current"))


# ---------- _parse_copilot_jsonl ----------


class TestParseCopilotJsonl(unittest.TestCase):
    def test_extracts_last_assistant_message_and_result_session_id(self) -> None:
        out = "\n".join([
            '{"type":"assistant.message","data":{"content":"draft"}}',
            '{"type":"assistant.message","data":{"content":"final"}}',
            '{"type":"result","sessionId":"copilot-session-123","exitCode":0}',
        ])

        text, session_id, exit_code = duet._parse_copilot_jsonl(out)

        self.assertEqual(text, "final")
        self.assertEqual(session_id, "copilot-session-123")
        self.assertEqual(exit_code, 0)

    def test_extracts_text_from_list_content(self) -> None:
        out = "\n".join([
            '{"type":"assistant.message","data":{"content":[{"text":"hello"},{"content":" world"}]}}',
            '{"type":"result","sessionId":"sid","exitCode":0}',
        ])

        text, session_id, exit_code = duet._parse_copilot_jsonl(out)

        self.assertEqual(text, "hello world")
        self.assertEqual(session_id, "sid")
        self.assertEqual(exit_code, 0)

    def test_empty_trailing_content_does_not_overwrite_reply(self) -> None:
        # Real Copilot streams can emit an empty assistant.message before and/or
        # after the substantive one; the `if text:` guard must keep the last
        # NON-EMPTY reply rather than letting a blank event clobber it.
        out = "\n".join([
            '{"type":"assistant.message","data":{"content":""}}',
            '{"type":"assistant.message","data":{"content":"the real answer"}}',
            '{"type":"assistant.message","data":{"content":[]}}',
            '{"type":"result","sessionId":"sid","exitCode":0}',
        ])

        text, session_id, exit_code = duet._parse_copilot_jsonl(out)

        self.assertEqual(text, "the real answer")
        self.assertEqual(session_id, "sid")
        self.assertEqual(exit_code, 0)

    def test_empty_returns_no_session(self) -> None:
        self.assertEqual(duet._parse_copilot_jsonl(""), ("", None, None))

    def test_malformed_line_raises_value_error(self) -> None:
        with self.assertRaises(ValueError):
            duet._parse_copilot_jsonl("not json")


# ---------- _parse_opencode_jsonl ----------


class TestParseOpencodeJsonl(unittest.TestCase):
    def test_extracts_text_and_session_id(self) -> None:
        out = "\n".join([
            '{"type":"step_start","sessionID":"ses_abc","part":{"type":"step-start"}}',
            '{"type":"text","sessionID":"ses_abc","part":{"type":"text","text":"PONG","id":"p1"}}',
            '{"type":"step_finish","sessionID":"ses_abc","part":{"type":"step-finish"}}',
        ])

        text, session_id, error = duet._parse_opencode_jsonl(out)

        self.assertEqual(text, "PONG")
        self.assertEqual(session_id, "ses_abc")
        self.assertIsNone(error)

    def test_concatenates_multiple_distinct_text_parts(self) -> None:
        # Text split around a tool call arrives as two parts with distinct ids;
        # both are kept, in arrival order.
        out = "\n".join([
            '{"type":"text","sessionID":"ses_x","part":{"type":"text","text":"Let me check.","id":"p1"}}',
            '{"type":"text","sessionID":"ses_x","part":{"type":"text","text":"Done.","id":"p2"}}',
        ])

        text, session_id, error = duet._parse_opencode_jsonl(out)

        self.assertEqual(text, "Let me check.\nDone.")
        self.assertEqual(session_id, "ses_x")
        self.assertIsNone(error)

    def test_streamed_part_last_write_wins(self) -> None:
        # A part re-emitted as it grows (same id) must not duplicate; last wins.
        out = "\n".join([
            '{"type":"text","sessionID":"ses_x","part":{"type":"text","text":"PO","id":"p1"}}',
            '{"type":"text","sessionID":"ses_x","part":{"type":"text","text":"PONG","id":"p1"}}',
        ])

        text, _, _ = duet._parse_opencode_jsonl(out)

        self.assertEqual(text, "PONG")

    def test_error_event_is_surfaced(self) -> None:
        # `opencode run` exits 0 even on model errors; the failure is an error
        # event in the stream, so the parser must report it.
        out = ('{"type":"error","sessionID":"ses_x","error":{"name":"UnknownError",'
               '"data":{"message":"Model not found: foo."}}}')

        text, session_id, error = duet._parse_opencode_jsonl(out)

        self.assertEqual(text, "")
        self.assertEqual(session_id, "ses_x")
        self.assertEqual(error, "Model not found: foo.")

    def test_non_json_banner_lines_are_skipped(self) -> None:
        # A fresh machine can print a one-time DB-migration banner; tolerate it
        # rather than treating the whole turn as malformed.
        out = "\n".join([
            "Performing one time database migration...",
            '{"type":"text","sessionID":"ses_x","part":{"type":"text","text":"ok","id":"p1"}}',
        ])

        text, session_id, error = duet._parse_opencode_jsonl(out)

        self.assertEqual(text, "ok")
        self.assertEqual(session_id, "ses_x")
        self.assertIsNone(error)

    def test_string_error_payload_is_surfaced(self) -> None:
        # OpenCode documents a dict error payload, but a plain-string one must
        # surface verbatim rather than degrading to "unknown error".
        out = '{"type":"error","sessionID":"ses_x","error":"Model not found: foo"}'

        text, session_id, error = duet._parse_opencode_jsonl(out)

        self.assertEqual(text, "")
        self.assertEqual(session_id, "ses_x")
        self.assertEqual(error, "Model not found: foo")

    def test_idless_part_does_not_alias_real_id(self) -> None:
        # An id-less text part must not collide with a real part whose id is the
        # bare integer the old `len(parts)` fallback would have produced ("0").
        # Both texts must survive, in arrival order.
        out = "\n".join([
            '{"type":"text","sessionID":"ses_x","part":{"type":"text","text":"A"}}',
            '{"type":"text","sessionID":"ses_x","part":{"type":"text","text":"B","id":"0"}}',
        ])

        text, _, _ = duet._parse_opencode_jsonl(out)

        self.assertEqual(text, "A\nB")

    def test_empty_returns_no_session(self) -> None:
        self.assertEqual(duet._parse_opencode_jsonl(""), ("", None, None))


# ---------- _parse_gemini_session_id ----------


class TestParseGeminiSessionId(unittest.TestCase):
    def test_extracts_session_id_from_json_stdout(self) -> None:
        stdout = '{"response":"ok","session_id":"gemini-session-123"}'
        self.assertEqual(
            duet._parse_gemini_session_id(stdout),
            "gemini-session-123",
        )

    def test_missing_or_malformed_returns_none(self) -> None:
        self.assertIsNone(duet._parse_gemini_session_id(""))
        self.assertIsNone(duet._parse_gemini_session_id('{"response":"ok"}'))
        self.assertIsNone(duet._parse_gemini_session_id("not json"))


# ---------- parse_recap_headers ----------


class TestParseRecapHeaders(unittest.TestCase):
    def test_all_three_headers(self) -> None:
        text = (
            "RECAP: did the thing\n"
            "FILES: a.py, b.md\n"
            "STATUS: implementing\n"
            "\n"
            "body...\n"
        )
        self.assertEqual(
            duet.parse_recap_headers(text),
            {"recap": "did the thing", "files": "a.py, b.md",
             "status": "implementing"},
        )

    def test_unknown_status_returns_none(self) -> None:
        text = "RECAP: ok\nSTATUS: bogus_value\n"
        parsed = duet.parse_recap_headers(text)
        self.assertEqual(parsed["recap"], "ok")
        self.assertIsNone(parsed["status"])

    def test_missing_headers_remain_none(self) -> None:
        self.assertEqual(
            duet.parse_recap_headers(""),
            {"recap": None, "files": None, "status": None},
        )

    def test_empty_value_becomes_none(self) -> None:
        # `value or None` collapses empty strings.
        text = "RECAP:   \nFILES: foo.py\n"
        parsed = duet.parse_recap_headers(text)
        self.assertIsNone(parsed["recap"])
        self.assertEqual(parsed["files"], "foo.py")

    def test_only_first_ten_lines_scanned(self) -> None:
        # Pad with 10 non-header lines, then a header on line 11 — must be
        # ignored.
        text = "\n".join([f"line{i}" for i in range(10)]) + "\nRECAP: late\n"
        self.assertIsNone(duet.parse_recap_headers(text)["recap"])

    def test_partial_headers_some_present_some_absent(self) -> None:
        # A real turn often emits RECAP and FILES but omits the optional
        # STATUS line. Present headers parse; the absent one stays None.
        text = "RECAP: did the thing\nFILES: a.py\n\nbody...\n"
        self.assertEqual(
            duet.parse_recap_headers(text),
            {"recap": "did the thing", "files": "a.py", "status": None},
        )

    def test_lowercase_header_does_not_match(self) -> None:
        # Regex is uppercase-only; this is the documented format.
        self.assertIsNone(
            duet.parse_recap_headers("recap: lower\n")["recap"]
        )

    def test_leading_whitespace_blocks_match(self) -> None:
        # `^(RECAP|FILES|STATUS):` requires the header at column 0.
        self.assertIsNone(
            duet.parse_recap_headers("  RECAP: indented\n")["recap"]
        )

    def test_all_status_enum_values_accepted(self) -> None:
        for status in [
            "planning", "implementing", "reviewing",
            "requesting-changes", "ready-for-review", "converged",
        ]:
            with self.subTest(status=status):
                parsed = duet.parse_recap_headers(f"STATUS: {status}\n")
                self.assertEqual(parsed["status"], status)


# ---------- extract_files_heuristic ----------


class TestExtractFilesHeuristic(unittest.TestCase):
    def test_simple_extension_match(self) -> None:
        self.assertEqual(
            duet.extract_files_heuristic("edited foo.py and bar.md."),
            ["foo.py", "bar.md"],
        )

    def test_dedup_repeated_paths(self) -> None:
        self.assertEqual(
            duet.extract_files_heuristic("edited foo.py twice; foo.py again"),
            ["foo.py"],
        )

    def test_backticked_paths_listed_first(self) -> None:
        # The backticked-codes pass runs before the full-text pass, so
        # paths inside `…` appear earlier in the result even when they
        # come later in the original text.
        text = "edited foo.py and `bar.md`"
        self.assertEqual(
            duet.extract_files_heuristic(text),
            ["bar.md", "foo.py"],
        )

    def test_same_file_in_backticks_and_plain_dedups(self) -> None:
        # The same path appearing both in backticks and in plain prose is
        # emitted once — the backtick pass adds it, the plain pass dedups.
        self.assertEqual(
            duet.extract_files_heuristic("see `foo.py` then foo.py again"),
            ["foo.py"],
        )

    def test_path_with_directory_separator(self) -> None:
        self.assertEqual(
            duet.extract_files_heuristic("touched scripts/smoke.sh"),
            ["scripts/smoke.sh"],
        )

    def test_cap_at_eight(self) -> None:
        text = " ".join(f"file{i}.py" for i in range(12))
        result = duet.extract_files_heuristic(text)
        self.assertEqual(len(result), 8)
        self.assertEqual(result, [f"file{i}.py" for i in range(8)])

    def test_unknown_extension_ignored(self) -> None:
        # `.xyz` not in the regex's allowed extensions.
        self.assertEqual(
            duet.extract_files_heuristic("see thing.xyz now"),
            [],
        )

    def test_empty_text(self) -> None:
        self.assertEqual(duet.extract_files_heuristic(""), [])


# ---------- reasoning helpers ----------


class TestReasoningHelpers(unittest.TestCase):
    def test_validate_accepts_known_levels(self) -> None:
        for level in duet.REASONING_LEVELS:
            with self.subTest(level=level):
                duet.validate_reasoning(level, "test")  # no raise

    def test_validate_accepts_none(self) -> None:
        duet.validate_reasoning(None, "test")  # no raise

    def test_validate_rejects_unknown(self) -> None:
        with self.assertRaises(SystemExit):
            duet.validate_reasoning("ultra", "test")

    def test_effective_uses_agent_override(self) -> None:
        agent = duet.Agent(name="x", backend="claude", reasoning_effort="high")
        self.assertEqual(duet.effective_reasoning(agent, "low"), "high")

    def test_effective_falls_back_to_cfg(self) -> None:
        agent = duet.Agent(name="x", backend="claude")
        self.assertEqual(duet.effective_reasoning(agent, "low"), "low")

    def test_effective_returns_none_when_neither_set(self) -> None:
        agent = duet.Agent(name="x", backend="claude")
        self.assertIsNone(duet.effective_reasoning(agent, None))

    def test_reasoning_maps_cover_all_levels(self) -> None:
        # Guards against a duet-level addition that forgets the per-backend
        # mapping. `scripts/check_reasoning_levels.py` covers the cmd-emission
        # side; this is the data-coverage half.
        for level in duet.REASONING_LEVELS:
            with self.subTest(level=level):
                self.assertIn(level, duet.CLAUDE_REASONING_MAP)
                self.assertIn(level, duet.CODEX_REASONING_MAP)
                self.assertIn(level, duet.GEMINI_REASONING_MAP)
                self.assertIn(level, duet.COPILOT_REASONING_MAP)
                self.assertIn(level, duet.OPENCODE_REASONING_MAP)
                self.assertIn(level, duet.CLAUDE_REASONING_PROMPT_PREFIX)
                self.assertIn(level, duet.GEMINI_REASONING_PROMPT_PREFIX)
                self.assertIn(level, duet.COPILOT_REASONING_PROMPT_PREFIX)
                self.assertIn(level, duet.OPENCODE_REASONING_PROMPT_PREFIX)

    def test_codex_reasoning_levels_pass_through_exactly(self) -> None:
        # Model support varies. Duet must not silently change the requested
        # value before Codex validates it for the selected model.
        self.assertEqual(
            duet.CODEX_REASONING_MAP,
            {level: level for level in duet.REASONING_LEVELS},
        )


class TestAgentExitError(unittest.TestCase):
    def test_stderr_is_primary_across_all_adapter_exit_shapes(self) -> None:
        cases = (
            ("claude", 1, ""),
            ("codex", 2, "\ncmd: codex exec …"),
            ("gemini", 55, ""),
            ("copilot", 1, ""),
            ("opencode", 9, ""),
        )
        for label, rc, extra in cases:
            with self.subTest(adapter=label):
                msg = duet._agent_exit_error(
                    label, rc, "ignored stdout", "real error", extra=extra
                )
                self.assertEqual(
                    msg, f"{label} exited {rc}\nstderr:\nreal error{extra}"
                )
                self.assertNotIn("ignored stdout", msg)

    def test_blank_stderr_falls_back_to_stdout_tail(self) -> None:
        msg = duet._agent_exit_error("claude", 1, '{"error":"boom"}', "")
        self.assertIn("stdout (tail):", msg)
        self.assertIn('{"error":"boom"}', msg)

    def test_stdout_tail_is_bounded(self) -> None:
        msg = duet._agent_exit_error("codex", 1, "x" * 100_000, "  \n")
        self.assertLess(
            len(msg), duet.AGENT_ERROR_STDOUT_TAIL_CHARS + 200
        )
        self.assertIn("stdout (tail):", msg)

    def test_extra_suffix_survives(self) -> None:
        msg = duet._agent_exit_error("codex", 2, "", "bad flag",
                                     extra="\ncmd: codex exec …")
        self.assertTrue(msg.endswith("\ncmd: codex exec …"))

    def test_both_streams_blank(self) -> None:
        msg = duet._agent_exit_error("gemini", 55, "", "")
        self.assertEqual(msg, "gemini exited 55\nstderr:\n")


class TestErrorSummaryBounds(unittest.TestCase):
    def test_first_line_is_kept(self) -> None:
        self.assertEqual(
            duet._error_summary("first\nsecond", "fb"), "first"
        )

    def test_empty_message_uses_fallback(self) -> None:
        self.assertEqual(duet._error_summary("", "fallback"), "fallback")

    def test_single_line_monster_is_capped(self) -> None:
        summary = duet._error_summary("y" * 400_000, "fb")
        self.assertEqual(len(summary), duet.ERROR_SUMMARY_MAX_CHARS)

    def test_stream_tail_bounds_and_labels_empty(self) -> None:
        self.assertEqual(duet._stream_tail(""), "(empty)")
        self.assertEqual(duet._stream_tail("  \n"), "(empty)")
        bounded = duet._stream_tail("z" * 10_000)
        self.assertEqual(len(bounded), duet.AGENT_ERROR_STDOUT_TAIL_CHARS + 1)
        self.assertTrue(bounded.startswith("…"))


class TestWorktreeDiagnostics(unittest.TestCase):
    def test_timeout_reports_exit_code_and_both_stream_tails(self) -> None:
        class TimedOutProcess:
            returncode = -15

            def __init__(self) -> None:
                self.calls = 0

            def communicate(self, timeout=None):
                self.calls += 1
                if self.calls == 1:
                    raise subprocess.TimeoutExpired("git worktree add", timeout)
                return "stdout detail", "Preparing worktree"

        proc = TimedOutProcess()
        with tempfile.TemporaryDirectory() as raw, \
                mock.patch.object(duet.subprocess, "Popen", return_value=proc), \
                mock.patch.object(duet, "_register_proc"), \
                mock.patch.object(duet, "_unregister_proc"), \
                mock.patch.object(duet, "_signal_proc_tree"):
            with self.assertRaisesRegex(
                RuntimeError,
                r"timed out \(rc=-15\): stderr: Preparing worktree "
                r"\| stdout: stdout detail",
            ):
                duet.setup_worktree(
                    pathlib.Path(raw), "duet/test", pathlib.Path(raw) / "wt"
                )




class TestSetupClone(unittest.TestCase):
    def _git(self, *args, cwd):
        subprocess.run(["git", *args], cwd=str(cwd), check=True,
                       capture_output=True, text=True)

    def _repo(self, root):
        src = root / "src"
        src.mkdir()
        self._git("init", "-b", "main", cwd=src)
        self._git("config", "user.email", "t@t", cwd=src)
        self._git("config", "user.name", "t", cwd=src)
        (src / "app.py").write_text("greet = 'hello'\n")
        self._git("add", ".", cwd=src)
        self._git("commit", "-m", "init", cwd=src)
        return src

    def _forged_ownership_state(self, root, cwd, path, branch, kind, legacy=False):
        prior = root / "prior"
        prior.mkdir(exist_ok=True)
        cfg = duet.DuetConfig(
            cwd=cwd, task="x", agents=[duet.Agent("lead", "claude"), duet.Agent("partner", "codex")],
        )
        state = duet._build_run_state(
            cfg, turns_used=0, history=[], finished_reason="max_turns",
            transcript_path=prior / "transcript.md", recap_path=prior / "recap.md",
            wt_path=path, wt_branch=branch,
        )
        state["owned_clone_path"] = str(path)
        if legacy:
            state.pop("owned_worktree_path", None)
            state.pop("worktree_kind", None)
        else:
            state.update(owned_worktree_path=str(path), worktree_kind=kind)
        duet._write_run_state(prior / "state.json", state)
        return prior

    def _continued_notice(self, prior, *extra):
        parser = duet._build_arg_parser()
        args = parser.parse_args([
            "--continue", str(prior), "--dry-run", "--turns", "1", "--no-metrics",
            "--runs-dir", str(prior.parent / "continued"), *extra,
        ])
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()), \
                mock.patch.object(duet, "_register_run_in_home_index"):
            cfg = duet.build_continue_config(str(prior), args, parser, {})
            state = duet.run_duet(cfg)
        self.assertEqual(state["finished_reason"], "max_turns")
        return output.getvalue(), state

    def test_forged_clone_ownership_never_grants_drop_for_other_roots(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw).resolve()
            src = self._repo(root)
            nested_root = src / "nested"
            nested_root.mkdir()
            nested = self._repo(nested_root)
            other_root = root / "other"
            other_root.mkdir()
            other = self._repo(other_root)
            wrong_origin = duet.setup_clone(other, "duet/r1", root / "wrong-origin")
            self._git("switch", "-c", "duet/r1", cwd=other)
            subdir = src / "subdir"
            subdir.mkdir()
            alias = root / "main-alias"
            alias.symlink_to(src, target_is_directory=True)
            fixtures = (
                ("cwd", src, src, "duet/r1"),
                ("ancestor", nested, src, "duet/r1"),
                ("unrelated", src, other, "duet/r1"),
                ("wrong-origin", src, wrong_origin, "duet/r1"),
                ("subdirectory", src, subdir, "duet/r1"),
                ("symlink-to-cwd", src, alias, "duet/r1"),
            )
            for name, cwd, path, branch in fixtures:
                for legacy in (False, True):
                    with self.subTest(name=name, legacy=legacy):
                        prior = self._forged_ownership_state(root, cwd, path, branch, "clone", legacy)
                        output, _ = self._continued_notice(prior)
                        self.assertNotIn("drop:", output)
                        self.assertNotIn("rm -rf", output)

    def test_user_clone_with_same_origin_and_duet_branch_never_restores_ownership(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw).resolve()
            src = self._repo(root)
            clone = root / "user clone"
            self._git("clone", str(src), str(clone), cwd=root)
            self._git("switch", "-c", "duet/r1", cwd=clone)
            for legacy in (False, True):
                for trust in (False, True):
                    with self.subTest(legacy=legacy, trust=trust):
                        prior = self._forged_ownership_state(root, src, clone, "duet/r1", "clone", legacy)
                        output, state = self._continued_notice(prior, *(["--trust-state"] if trust else []))
                        self.assertNotIn("drop:", output)
                        self.assertIsNone(state["owned_worktree_path"])
                        self.assertEqual(state["worktree_kind"], "clone")
            self.assertTrue((clone / "app.py").is_file())

    def test_forged_linked_ownership_requires_membership_and_duet_branch(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw).resolve()
            src = self._repo(root)
            feature = duet.setup_worktree(src, "feature/user-work", root / "feature")
            genuine = duet.setup_worktree(src, "duet/r1", root / "genuine")
            other_root = root / "other"
            other_root.mkdir()
            other = self._repo(other_root)
            unrelated = duet.setup_worktree(other, "duet/r1", root / "unrelated")
            fixtures = (
                (feature, "feature/user-work"),
                (feature, "duet/r1"),
                (genuine, "duet/forged"),
                (unrelated, "duet/r1"),
            )
            for path, branch in fixtures:
                with self.subTest(path=path, branch=branch):
                    prior = self._forged_ownership_state(root, src, path, branch, "linked")
                    output, _ = self._continued_notice(prior)
                    self.assertNotIn("drop:", output)

    def test_linked_ownership_survives_legacy_and_repeated_continuation(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw).resolve()
            src = self._repo(root)
            prior = root / "prior"
            prior.mkdir()
            cfg = duet.DuetConfig(
                cwd=src, task="x", agents=[duet.Agent("lead", "claude"), duet.Agent("partner", "codex")],
                worktree=True, worktree_root=root / "trees",
            )
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                path, branch = duet._setup_run_worktree(cfg, "r1", prior)
                duet._print_worktree_notice(cfg, path, branch)
            self.assertIn("worktree remove", output.getvalue())
            state = duet._build_run_state(
                cfg, turns_used=0, history=[], finished_reason="max_turns",
                transcript_path=prior / "transcript.md", recap_path=prior / "recap.md",
                wt_path=path, wt_branch=branch,
            )
            state.pop("owned_worktree_path")
            state.pop("worktree_kind")
            duet._write_run_state(prior / "state.json", state)
            for _ in range(2):
                output, state = self._continued_notice(prior)
                self.assertIn("worktree remove", output)
                self.assertIn("branch -D duet/r1", output)
                self.assertNotIn("rm -rf", output)
                prior = root / "next-prior"
                prior.mkdir(exist_ok=True)
                duet._write_run_state(prior / "state.json", state)
            output, _ = self._continued_notice(prior, "--worktree-path", str(path))
            self.assertNotIn("drop:", output)

    def test_setup_clone_is_an_independent_repo_with_the_duet_branch(self) -> None:
        # v2 peers get a clone, not a linked worktree: independent repo identity
        # means v2 cannot resolve their location to the canonical checkout.
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            src = self._repo(root)
            dest = duet.setup_clone(src, "duet/r1", root / "clone")
            self.assertEqual((dest / "app.py").read_text(), "greet = 'hello'\n")
            branch = subprocess.run(["git", "-C", str(dest), "rev-parse",
                                     "--abbrev-ref", "HEAD"],
                                    capture_output=True, text=True, check=True)
            self.assertEqual(branch.stdout.strip(), "duet/r1")
            listed = subprocess.run(["git", "-C", str(src), "worktree", "list"],
                                    capture_output=True, text=True, check=True)
            self.assertNotIn(str(dest), listed.stdout)
            self.assertFalse(duet._is_linked_worktree(dest))

    def test_setup_clone_refuses_an_existing_destination(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            dest = pathlib.Path(raw) / "clone"
            dest.mkdir()
            with self.assertRaisesRegex(RuntimeError, "already exists"):
                duet.setup_clone(pathlib.Path(raw), "duet/r1", dest)

    def test_setup_clone_from_nested_cwd_preserves_source_checkout_head(self) -> None:
        # The slug keeps only the first 80 characters of the path, so a short
        # parent keeps "nested dir" inside the slug whatever TMPDIR is.
        with tempfile.TemporaryDirectory(prefix="duet source ",
                                         dir=pathlib.Path("/tmp").resolve()) as raw:
            root = pathlib.Path(raw).resolve()
            src = self._repo(root)
            linked = duet.setup_worktree(src, "source-peer", root / "linked source")
            (linked / "app.py").write_text("greet = 'linked'\n")
            self._git("commit", "-am", "linked change", cwd=linked)
            for source, content in ((src, "greet = 'hello'\n"), (linked, "greet = 'linked'\n")):
                with self.subTest(source=source):
                    nested = source / "nested dir"
                    nested.mkdir()
                    cfg = duet.DuetConfig(
                        cwd=nested, worktree=True, require_worktree=True,
                        agents=[duet.Agent("lead", "codex"), duet.Agent("partner", "opencode")],
                    )
                    with mock.patch.object(duet, "_OPENCODE_CLI_MAJOR", 2), \
                            mock.patch.object(pathlib.Path, "home", return_value=root / "home"), \
                            contextlib.redirect_stdout(io.StringIO()):
                        self.assertEqual(
                            duet._worktree_dest(cfg, "opencode", "r1", root / "runs"),
                            duet._worktree_dest(dataclasses.replace(cfg, cwd=source), "opencode", "r1", root / "runs"),
                        )
                        clone, _ = duet._setup_run_worktree(cfg, "r1", root / "runs")
                    self.assertEqual(cfg.cwd, nested)
                    self.assertEqual(cfg.agents[1].cwd_override, clone)
                    self.assertEqual((clone / "app.py").read_text(), content)
                    self.assertFalse((clone / "nested dir").exists())
                    self.assertEqual(duet._git_value(clone, "rev-parse", "HEAD"),
                                     duet._git_value(source, "rev-parse", "HEAD"))
                    (clone / "app.py").write_text("peer edit\n")
                    self.assertEqual((source / "app.py").read_text(), content)
                    self.assertEqual(duet._git_value(source, "status", "--porcelain"), "")

    def test_is_linked_worktree_distinguishes_clone_from_worktree(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            src = self._repo(root)
            wt = root / "wt"
            self._git("worktree", "add", "-b", "wb", str(wt), cwd=src)
            clone = duet.setup_clone(src, "duet/r1", root / "clone")
            self.assertTrue(duet._is_linked_worktree(wt))
            self.assertFalse(duet._is_linked_worktree(clone))

    def test_v2_opencode_reuse_refuses_a_linked_worktree(self) -> None:
        # v2 resolves linked worktree sessions to the canonical checkout, so
        # --worktree-path must hand v2 an independent clone, never a worktree.
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            src = self._repo(root)
            wt = root / "wt"
            self._git("worktree", "add", "-b", "wb", str(wt), cwd=src)
            cfg = duet.DuetConfig(
                cwd=src,
                agents=[duet.Agent("lead", "opencode", role="reviewer"),
                        duet.Agent("partner", "opencode", role="coder")],
                worktree_path=wt,
                require_worktree=True,
            )
            with mock.patch.object(duet, "_OPENCODE_CLI_MAJOR", 2):
                with self.assertRaises(duet.RunSetupError):
                    duet._setup_run_worktree(cfg, "r1", root / "runs" / "r1")

    def test_notice_for_unowned_checkout_has_no_drop_hint_or_version_probe(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw)
            src = self._repo(root)
            cfg = duet.DuetConfig(
                cwd=src, agents=[duet.Agent("lead", "codex"),
                                 duet.Agent("partner", "opencode")],
                worktree_path=src,
            )
            with mock.patch.object(duet, "_OPENCODE_CLI_MAJOR", 2):
                path, branch = duet._setup_run_worktree(cfg, "r1", root / "runs")
            output = io.StringIO()
            with mock.patch.object(duet, "opencode_cli_major", side_effect=AssertionError("cleanup probed version")), \
                    mock.patch.object(duet, "_is_linked_worktree", side_effect=AssertionError("cleanup probed git")), \
                    contextlib.redirect_stdout(output):
                duet._print_worktree_notice(cfg, path, branch)
            self.assertIn("review:", output.getvalue())
            self.assertNotIn("drop:", output.getvalue())

    def test_clone_drop_hint_is_limited_to_the_creating_invocation(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw).resolve()
            src = self._repo(root)
            prior = root / "prior"
            prior.mkdir()
            cfg = duet.DuetConfig(
                cwd=src, agents=[duet.Agent("lead", "codex"),
                                 duet.Agent("partner", "opencode")],
                task="x", worktree=True, worktree_root=root / "owned clones",
            )
            with mock.patch.object(duet, "_OPENCODE_CLI_MAJOR", 2), \
                    contextlib.redirect_stdout(io.StringIO()):
                clone, branch = duet._setup_run_worktree(cfg, "r1", prior)
                state = duet._build_run_state(
                    cfg, turns_used=0, history=[], finished_reason="max_turns",
                    transcript_path=prior / "transcript.md", recap_path=prior / "recap.md",
                    wt_path=clone, wt_branch=branch,
                )
                self.assertEqual(state["owned_worktree_path"], str(clone))
                self.assertEqual(state["worktree_kind"], "clone")
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    duet._print_worktree_notice(cfg, clone, branch)
                self.assertIn(f"drop:   rm -rf -- {shlex.quote(str(clone))}", output.getvalue())
                duet._write_run_state(prior / "state.json", state)
                for override in (None, clone, src):
                    with self.subTest(override=override):
                        parser = duet._build_arg_parser()
                        argv = ["--continue", str(prior)]
                        if override is not None:
                            argv += ["--worktree-path", str(override)]
                        args = parser.parse_args(argv)
                        continued = duet.build_continue_config(str(prior), args, parser, {})
                        path, branch = duet._setup_run_worktree(continued, "r2", root / "r2")
                        output = io.StringIO()
                        with contextlib.redirect_stdout(output), \
                                mock.patch.object(duet, "opencode_cli_major", side_effect=AssertionError("cleanup probed")):
                            duet._print_worktree_notice(continued, path, branch)
                        self.assertIn("fetch", output.getvalue())
                        self.assertNotIn("drop:", output.getvalue())
                        self.assertIsNone(continued._owned_worktree_path)

    def test_same_run_id_in_two_repositories_creates_distinct_clones(self) -> None:
        # The slug keeps only the first 80 characters of the repository path,
        # so a short parent keeps the two roots distinct whatever TMPDIR is.
        with tempfile.TemporaryDirectory(dir=pathlib.Path("/tmp").resolve()) as raw:
            root = pathlib.Path(raw).resolve()
            clones = []
            for name in ("first", "second"):
                repo_root = root / name
                repo_root.mkdir()
                src = self._repo(repo_root)
                cfg = duet.DuetConfig(
                    cwd=src, agents=[duet.Agent("lead", "codex"),
                                     duet.Agent("partner", "opencode")],
                    worktree=True, require_worktree=True,
                )
                with mock.patch.object(duet, "_OPENCODE_CLI_MAJOR", 2), \
                        mock.patch.object(pathlib.Path, "home", return_value=root / "home"), \
                        contextlib.redirect_stdout(io.StringIO()):
                    clone, branch = duet._setup_run_worktree(cfg, "same-id", repo_root / "runs")
                self.assertEqual(branch, "duet/same-id")
                self.assertEqual(cfg.agents[1].cwd_override, clone)
                self.assertTrue((clone / ".git").is_dir())
                clones.append(clone)
            self.assertNotEqual(*clones)


class TestTimeoutScaling(unittest.TestCase):
    def test_no_levels_keeps_default(self) -> None:
        self.assertEqual(
            duet.resolve_default_per_turn_timeout([]),
            (duet.DEFAULT_TIMEOUT, None),
        )
        self.assertEqual(
            duet.resolve_default_per_turn_timeout([None, "medium", "low"]),
            (duet.DEFAULT_TIMEOUT, None),
        )

    def test_high_and_deeper_levels_scale(self) -> None:
        self.assertEqual(
            duet.resolve_default_per_turn_timeout(["high"]), (1200, "high")
        )
        self.assertEqual(
            duet.resolve_default_per_turn_timeout(["xhigh"]), (1800, "xhigh")
        )
        self.assertEqual(
            duet.resolve_default_per_turn_timeout(["max"]), (1800, "max")
        )

    def test_highest_effective_level_wins(self) -> None:
        self.assertEqual(
            duet.resolve_default_per_turn_timeout(["high", "max"]),
            (1800, "max"),
        )

    def test_overrides_can_mask_a_deep_global(self) -> None:
        # Callers pass per-agent *effective* levels: a global `max` that every
        # agent overrides to `low` must derive the plain default, while one
        # inheriting agent keeps the deep budget.
        self.assertEqual(
            duet.resolve_default_per_turn_timeout(["low", "low"]),
            (duet.DEFAULT_TIMEOUT, None),
        )
        self.assertEqual(
            duet.resolve_default_per_turn_timeout(["low", "max"]),
            (1800, "max"),
        )

    def test_untrusted_non_string_levels_are_ignored(self) -> None:
        self.assertEqual(
            duet.resolve_default_per_turn_timeout([True, 1800, {"x": 1}]),
            (duet.DEFAULT_TIMEOUT, None),
        )

    def test_yaml_without_timeout_derives_from_effective_agent_levels(self) -> None:
        args = duet.argparse.Namespace(timeout=None, reasoning=None)
        raw = {
            "reasoning": "max",
            "agents": [
                {"reasoning_effort": "low"},
                {"backend": "codex", "role": "coder"},
            ],
        }
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            timeout = duet._yaml_per_turn_timeout(raw, args)

        self.assertEqual(timeout, 1800)
        self.assertIn("reasoning max", stderr.getvalue())

    def test_xhigh_maps_to_xhigh_for_both_backends(self) -> None:
        self.assertEqual(duet.CLAUDE_REASONING_MAP["xhigh"], "xhigh")
        self.assertEqual(duet.CODEX_REASONING_MAP["xhigh"], "xhigh")

    def test_claude_minimal_maps_to_low(self) -> None:
        # Claude has no `minimal`; we route it to `low`.
        self.assertEqual(duet.CLAUDE_REASONING_MAP["minimal"], "low")

    def test_copilot_minimal_maps_to_none(self) -> None:
        # Copilot names its lowest documented effort level `none`.
        self.assertEqual(duet.COPILOT_REASONING_MAP["minimal"], "none")

    def test_gemini_reasoning_map_emits_no_effort_value(self) -> None:
        for level in duet.REASONING_LEVELS:
            with self.subTest(level=level):
                self.assertEqual(duet.GEMINI_REASONING_MAP[level], "")

    def test_opencode_reasoning_map_is_identity(self) -> None:
        # OpenCode joins variants as model#variant (v2) or --variant (v1); duet
        # passes each level through unchanged instead of remapping it.
        for level in duet.REASONING_LEVELS:
            with self.subTest(level=level):
                self.assertEqual(duet.OPENCODE_REASONING_MAP[level], level)


# ---------- parse_partner ----------


class TestParsePartner(unittest.TestCase):
    def test_backend_with_role(self) -> None:
        agent = duet.parse_partner("codex:planner")
        self.assertEqual(agent.backend, "codex")
        self.assertEqual(agent.role, "planner")
        self.assertEqual(agent.name, "codex-planner")

    def test_backend_only_uses_default_role(self) -> None:
        agent = duet.parse_partner("codex")
        self.assertEqual(agent.backend, "codex")
        self.assertEqual(agent.role, "coder")  # default
        self.assertEqual(agent.name, "codex-coder")

    def test_explicit_default_role(self) -> None:
        agent = duet.parse_partner("claude", default_role="planner")
        self.assertEqual(agent.role, "planner")
        self.assertEqual(agent.name, "claude-planner")
        self.assertEqual(agent.model, "sonnet")

    def test_explicit_claude_model_overrides_default(self) -> None:
        agent = duet.Agent(
            name="claude-planner",
            backend="claude",
            role="planner",
            model="opus",
        )

        self.assertEqual(agent.model, "opus")

    def test_empty_backend_raises(self) -> None:
        with self.assertRaises(SystemExit):
            duet.parse_partner(":coder")
        with self.assertRaises(SystemExit):
            duet.parse_partner("")

    def test_gemini_backend_with_role(self) -> None:
        agent = duet.parse_partner("gemini:coder")
        self.assertEqual(agent.backend, "gemini")
        self.assertEqual(agent.role, "coder")
        self.assertEqual(agent.name, "gemini-coder")

    def test_copilot_backend_with_role(self) -> None:
        agent = duet.parse_partner("copilot:coder")
        self.assertEqual(agent.backend, "copilot")
        self.assertEqual(agent.role, "coder")
        self.assertEqual(agent.name, "copilot-coder")


# ---------- _build_cfg_from_cli ----------


class TestBuildCfgFromCli(unittest.TestCase):
    def _parse(self, *argv: str):
        parser = duet._build_arg_parser()
        return parser, parser.parse_args(list(argv))

    def test_lead_and_partner_models_attach_to_cli_agents(self) -> None:
        parser, args = self._parse(
            "--task", "x",
            "--lead", "claude:reviewer",
            "--partner", "codex:coder",
            "--lead-model", "claude-opus-4-5",
            "--partner-model", "gpt-5",
        )

        cfg = duet._build_cfg_from_cli(args, parser, {})

        self.assertEqual(cfg.agents[0].backend, "claude")
        self.assertEqual(cfg.agents[0].role, "reviewer")
        self.assertEqual(cfg.agents[0].model, "claude-opus-4-5")
        self.assertEqual(cfg.agents[1].backend, "codex")
        self.assertEqual(cfg.agents[1].role, "coder")
        self.assertEqual(cfg.agents[1].model, "gpt-5")

    def test_empty_cli_model_flags_use_backend_defaults(self) -> None:
        parser, args = self._parse(
            "--task", "x",
            "--lead-model", "",
            "--partner-model", "",
        )

        cfg = duet._build_cfg_from_cli(args, parser, {})

        self.assertEqual(cfg.agents[0].model, "sonnet")
        self.assertIsNone(cfg.agents[1].model)

    def test_codex_fast_flags_are_tristate_and_mutually_exclusive(self) -> None:
        _, omitted = self._parse("--task", "x")
        _, enabled = self._parse("--task", "x", "--codex-fast")
        _, disabled = self._parse("--task", "x", "--no-codex-fast")

        self.assertIsNone(omitted.codex_fast)
        self.assertIs(enabled.codex_fast, True)
        self.assertIs(disabled.codex_fast, False)
        with self.assertRaises(SystemExit), \
                contextlib.redirect_stderr(io.StringIO()):
            self._parse("--task", "x", "--codex-fast", "--no-codex-fast")


# ---------- apply_resume_overrides ----------


class TestApplyResumeOverrides(unittest.TestCase):
    def test_resume_codex_partner_gets_session(self) -> None:
        agents = duet.apply_resume_overrides(
            [
                duet.Agent(name="claude-lead", backend="claude", role="planner"),
                duet.Agent(name="codex-partner", backend="codex", role="coder"),
            ],
            resume_codex="codex-sid",
            rename_slots=True,
        )

        self.assertEqual(agents[0].name, "claude-lead")
        self.assertIsNone(agents[0].session_id)
        self.assertEqual(agents[1].name, "codex-partner")
        self.assertEqual(agents[1].session_id, "codex-sid")

    def test_resume_codex_preserves_explicit_codex_lead(self) -> None:
        agents = duet.apply_resume_overrides(
            [
                duet.Agent(name="codex-planner", backend="codex", role="planner"),
                duet.Agent(name="codex-reviewer", backend="codex", role="reviewer"),
            ],
            resume_codex="codex-sid",
            rename_slots=True,
        )

        self.assertEqual(agents[0].name, "codex-lead")
        self.assertEqual(agents[0].role, "planner")
        self.assertIsNone(agents[0].session_id)
        self.assertEqual(agents[1].name, "codex-partner")
        self.assertEqual(agents[1].role, "reviewer")
        self.assertEqual(agents[1].session_id, "codex-sid")

    def test_resume_codex_lead_moves_to_partner(self) -> None:
        agents = duet.apply_resume_overrides(
            [
                duet.Agent(name="codex-planner", backend="codex", role="planner"),
                duet.Agent(name="claude-coder", backend="claude", role="coder"),
            ],
            resume_codex="codex-sid",
            rename_slots=True,
        )

        self.assertEqual(agents[0].name, "claude-lead")
        self.assertEqual(agents[0].role, "planner")
        self.assertIsNone(agents[0].session_id)
        self.assertEqual(agents[1].name, "codex-partner")
        self.assertEqual(agents[1].role, "coder")
        self.assertEqual(agents[1].session_id, "codex-sid")

    def test_resume_codex_move_preserves_model(self) -> None:
        agents = duet.apply_resume_overrides(
            [
                duet.Agent(
                    name="codex-planner",
                    backend="codex",
                    role="planner",
                    model="gpt-5",
                ),
                duet.Agent(
                    name="claude-coder",
                    backend="claude",
                    role="coder",
                    model="claude-sonnet-4-6",
                ),
            ],
            resume_codex="codex-sid",
            rename_slots=True,
        )

        self.assertEqual(agents[0].backend, "claude")
        self.assertEqual(agents[0].model, "claude-sonnet-4-6")
        self.assertEqual(agents[1].backend, "codex")
        self.assertEqual(agents[1].session_id, "codex-sid")
        self.assertEqual(agents[1].model, "gpt-5")

    def test_resume_claude_partner_moves_to_lead(self) -> None:
        agents = duet.apply_resume_overrides(
            [
                duet.Agent(name="codex-planner", backend="codex", role="planner"),
                duet.Agent(name="claude-coder", backend="claude", role="coder"),
            ],
            resume_claude="claude-sid",
            rename_slots=True,
        )

        self.assertEqual(agents[0].name, "claude-lead")
        self.assertEqual(agents[0].backend, "claude")
        self.assertEqual(agents[0].role, "planner")
        self.assertEqual(agents[0].session_id, "claude-sid")
        self.assertEqual(agents[1].name, "codex-partner")
        self.assertEqual(agents[1].role, "coder")

    def test_resume_claude_preserves_explicit_claude_partner(self) -> None:
        agents = duet.apply_resume_overrides(
            [
                duet.Agent(name="claude-planner", backend="claude", role="planner"),
                duet.Agent(name="claude-reviewer", backend="claude",
                           role="reviewer"),
            ],
            resume_claude="claude-sid",
            rename_slots=True,
        )

        self.assertEqual(agents[0].name, "claude-lead")
        self.assertEqual(agents[0].role, "planner")
        self.assertEqual(agents[0].session_id, "claude-sid")
        self.assertEqual(agents[1].name, "claude-partner")
        self.assertEqual(agents[1].role, "reviewer")
        self.assertIsNone(agents[1].session_id)

    def test_resume_both_yields_claude_lead_and_codex_partner(self) -> None:
        agents = duet.apply_resume_overrides(
            [
                duet.Agent(name="codex-planner", backend="codex", role="planner"),
                duet.Agent(name="claude-coder", backend="claude", role="coder"),
            ],
            resume_claude="claude-sid",
            resume_codex="codex-sid",
            rename_slots=True,
        )

        self.assertEqual([(a.backend, a.session_id) for a in agents],
                         [("claude", "claude-sid"), ("codex", "codex-sid")])


# ---------- validate_config / Codex isolation guards ----------


class TestConfigValidation(unittest.TestCase):
    def _cfg(self, agents: list[duet.Agent]) -> duet.DuetConfig:
        return duet.DuetConfig(cwd=_ROOT, agents=agents, task="x")

    def test_same_backend_unique_names_are_valid(self) -> None:
        cfg = self._cfg([
            duet.Agent(name="codex-lead", backend="codex", role="planner"),
            duet.Agent(name="codex-partner", backend="codex", role="coder"),
        ])
        duet.validate_config(cfg)

    def test_duplicate_agent_names_fail(self) -> None:
        cfg = self._cfg([
            duet.Agent(name="codex-peer", backend="codex", role="planner"),
            duet.Agent(name="codex-peer", backend="codex", role="coder"),
        ])
        with self.assertRaises(SystemExit):
            duet.validate_config(cfg)

    def test_unknown_backend_fails(self) -> None:
        cfg = self._cfg([
            duet.Agent(name="claude-lead", backend="claude", role="planner"),
            duet.Agent(name="other-partner", backend="other", role="coder"),
        ])
        with self.assertRaises(SystemExit):
            duet.validate_config(cfg)

    def test_invalid_worktree_for_fails(self) -> None:
        cfg = self._cfg([
            duet.Agent(name="claude-lead", backend="claude", role="planner"),
            duet.Agent(name="codex-partner", backend="codex", role="coder"),
        ])
        cfg.worktree_for = "nonexistent-agent"
        with self.assertRaises(SystemExit):
            duet.validate_config(cfg)


class TestCwdKeyedResumeGuards(unittest.TestCase):
    def test_missing_uuid_after_first_turn_fails_for_shared_cwd(self) -> None:
        lead = duet.Agent(name="codex-lead", backend="codex", role="planner")
        partner = duet.Agent(name="codex-partner", backend="codex", role="coder")
        cfg = duet.DuetConfig(cwd=_ROOT, agents=[lead, partner], task="x")
        partner.session_id = "codex-current"

        with self.assertRaises(duet.AgentRunError) as caught:
            duet.guard_cwd_keyed_resume_after_call(
                cfg, partner, first_turn_for_agent=True
            )
        self.assertEqual(caught.exception.finished_reason, duet.FINISHED_SETUP_ERROR)

    def test_missing_uuid_allowed_when_codex_peers_have_different_cwds(self) -> None:
        lead = duet.Agent(name="codex-lead", backend="codex", role="planner")
        partner = duet.Agent(
            name="codex-partner",
            backend="codex",
            role="coder",
            cwd_override=_ROOT.parent,
        )
        cfg = duet.DuetConfig(cwd=_ROOT, agents=[lead, partner], task="x")
        partner.session_id = "codex-current"

        duet.guard_cwd_keyed_resume_after_call(
            cfg, partner, first_turn_for_agent=True
        )

    def test_legacy_resume_marker_fails_before_call_for_shared_cwd(self) -> None:
        lead = duet.Agent(name="codex-lead", backend="codex", role="planner")
        partner = duet.Agent(
            name="codex-partner",
            backend="codex",
            role="coder",
            session_id="codex-current",
        )
        cfg = duet.DuetConfig(cwd=_ROOT, agents=[lead, partner], task="x")

        with self.assertRaises(duet.AgentRunError) as caught:
            duet.guard_cwd_keyed_resume_before_call(
                cfg, partner, first_turn_for_agent=False
            )
        self.assertEqual(caught.exception.finished_reason, duet.FINISHED_SETUP_ERROR)


# ---------- _markdown_fence ----------


class TestMarkdownFence(unittest.TestCase):
    def test_minimum_three_backticks(self) -> None:
        self.assertEqual(duet._markdown_fence(""), "```")
        self.assertEqual(duet._markdown_fence("no backticks here"), "```")

    def test_one_or_two_backticks_still_three(self) -> None:
        self.assertEqual(duet._markdown_fence("a `b` c"), "```")
        self.assertEqual(duet._markdown_fence("a ``b`` c"), "```")

    def test_three_backticks_grow_fence_to_four(self) -> None:
        self.assertEqual(duet._markdown_fence("``` python ```"), "````")

    def test_four_backticks_grow_fence_to_five(self) -> None:
        self.assertEqual(duet._markdown_fence("````"), "`````")

    def test_picks_longest_run(self) -> None:
        # Mixed runs: 1, 2, 3 backticks → fence is 4.
        text = "` and `` and ```"
        self.assertEqual(duet._markdown_fence(text), "````")

    def test_tildes_do_not_grow_fence(self) -> None:
        # `_markdown_fence` only counts backticks; tildes in content are
        # safe to wrap with `````.
        self.assertEqual(duet._markdown_fence("~~~~~~~~~~"), "```")


# ---------- _humanize_age ----------


class TestHumanizeAge(unittest.TestCase):
    def test_future_activity_is_clamped_to_zero(self) -> None:
        self.assertEqual(duet._humanize_age(-2), "0s ago")

    def test_seconds_bucket(self) -> None:
        self.assertEqual(duet._humanize_age(0), "0s ago")
        self.assertEqual(duet._humanize_age(59), "59s ago")

    def test_minutes_bucket(self) -> None:
        self.assertEqual(duet._humanize_age(60), "1m ago")
        self.assertEqual(duet._humanize_age(3599), "59m ago")

    def test_hours_bucket(self) -> None:
        self.assertEqual(duet._humanize_age(3600), "1h ago")
        self.assertEqual(duet._humanize_age(86399), "23h ago")

    def test_days_bucket_within_week(self) -> None:
        self.assertEqual(duet._humanize_age(86400), "1d ago")
        self.assertEqual(duet._humanize_age(6 * 86400), "6d ago")

    def test_days_bucket_beyond_week(self) -> None:
        # The fall-through branch is functionally identical to the
        # within-week branch; both report days. Test both paths.
        self.assertEqual(duet._humanize_age(7 * 86400), "7d ago")
        self.assertEqual(duet._humanize_age(30 * 86400), "30d ago")


# ---------- derive_status_heuristic ----------


class TestDeriveStatusHeuristic(unittest.TestCase):
    def test_sentinel_overrides_role(self) -> None:
        self.assertEqual(
            duet.derive_status_heuristic("planner", True), "converged"
        )
        self.assertEqual(
            duet.derive_status_heuristic("coder", True), "converged"
        )

    def test_role_to_status(self) -> None:
        self.assertEqual(
            duet.derive_status_heuristic("planner", False), "planning"
        )
        self.assertEqual(
            duet.derive_status_heuristic("coder", False), "implementing"
        )
        self.assertEqual(
            duet.derive_status_heuristic("reviewer", False), "reviewing"
        )
        self.assertEqual(
            duet.derive_status_heuristic("triage-reviewer", False), "reviewing"
        )

    def test_unknown_role_falls_through(self) -> None:
        self.assertEqual(
            duet.derive_status_heuristic("custom", False), "unknown"
        )

    def test_sentinel_overrides_custom_role(self) -> None:
        # The sentinel short-circuits before any role check, so even a role
        # with no mapping reports converged when the sentinel fired.
        self.assertEqual(
            duet.derive_status_heuristic("custom", True), "converged"
        )


# ---------- _next_speaker_idx_from_state (continue mode) ----------


class TestNextSpeakerIdx(unittest.TestCase):
    def _agents(self) -> list:
        return [
            duet.Agent(name="claude-lead", backend="claude", role="planner"),
            duet.Agent(name="codex-partner", backend="codex", role="coder"),
        ]

    def test_next_is_the_other_agent_from_last_history_turn(self) -> None:
        # Last speaker was the partner → the lead speaks next, and vice versa.
        agents = self._agents()
        self.assertEqual(
            duet._next_speaker_idx_from_state(
                agents, {"history": [{"agent": "codex-partner"}]}), 0)
        self.assertEqual(
            duet._next_speaker_idx_from_state(
                agents, {"history": [{"agent": "claude-lead"}]}), 1)

    def test_falls_back_to_turn_parity_without_history(self) -> None:
        # No history: partner (idx 1) leads, so an even turn count means the
        # partner is up next, an odd count means the lead.
        agents = self._agents()
        self.assertEqual(
            duet._next_speaker_idx_from_state(agents, {"turns_used": 0}), 1)
        self.assertEqual(
            duet._next_speaker_idx_from_state(agents, {"turns_used": 3}), 0)

    def test_malformed_turns_used_defaults_to_partner(self) -> None:
        agents = self._agents()
        self.assertEqual(
            duet._next_speaker_idx_from_state(agents, {"turns_used": "x"}), 1)

    def test_setup_and_final_review_entries_do_not_choose_the_next_speaker(self) -> None:
        agents = self._agents()
        state = {"history": [
            {"turn": 1, "agent": agents[1].name, "forced": True},
            {"turn": 2, "agent": agents[0].name, "kind": "final_review"},
            {"turn": 0, "agent": agents[0].name, "kind": "kickoff"},
            {"turn": 0, "agent": agents[0].name, "kind": "seed_extract"},
        ]}
        self.assertEqual(duet._next_speaker_idx_from_state(agents, state), 0)

    def test_zero_turns_use_saved_opening_slot_or_legacy_recipe_default(self) -> None:
        agents = self._agents()
        failed_seed = {"turn": 0, "agent": agents[1].name, "kind": "seed_extract"}
        state = {"turns_used": 0, "history": [failed_seed]}
        self.assertEqual(duet._next_speaker_idx_from_state(agents, state), 1)
        state["task"] = duet.DEFAULT_CODEX_REVIEW_TASK
        self.assertEqual(duet._next_speaker_idx_from_state(agents, state), 0)
        state["start_speaker_idx"] = 1
        self.assertEqual(duet._next_speaker_idx_from_state(agents, state), 1)


# ---------- _resolve_opt_path ----------


class TestResolveOptPath(unittest.TestCase):
    def test_none_when_all_empty(self) -> None:
        self.assertIsNone(duet._resolve_opt_path())
        self.assertIsNone(duet._resolve_opt_path(None, "", None))

    def test_first_truthy_wins(self) -> None:
        # CLI flag (first arg) takes precedence over a config-file value.
        result = duet._resolve_opt_path("/tmp/cli", "/tmp/cfg")
        self.assertEqual(result, pathlib.Path("/tmp/cli").expanduser().resolve())

    def test_falls_back_to_later_candidate(self) -> None:
        result = duet._resolve_opt_path(None, "/tmp/cfg")
        self.assertEqual(result, pathlib.Path("/tmp/cfg").expanduser().resolve())

    def test_returns_absolute_resolved_path(self) -> None:
        result = duet._resolve_opt_path("relative/dir")
        self.assertTrue(result.is_absolute())


# ---------- _format_byte_size ----------


class TestFormatByteSize(unittest.TestCase):
    def test_bytes_below_one_kib(self) -> None:
        self.assertEqual(duet._format_byte_size(0), "0B")
        self.assertEqual(duet._format_byte_size(1023), "1023B")

    def test_kib_threshold_and_rounding(self) -> None:
        self.assertEqual(duet._format_byte_size(1024), "1.0KB")
        self.assertEqual(duet._format_byte_size(1536), "1.5KB")


# ---------- continuation state helpers ----------


class TestContinueStateHelpers(unittest.TestCase):
    def setUp(self) -> None:
        self.parser = duet.argparse.ArgumentParser()

    def test_state_int_prefers_cli_then_parses_saved_value(self) -> None:
        self.assertEqual(
            duet._state_int_or_arg(
                11, {"timeout": "bad"}, "timeout", 7,
                self.parser, "--continue",
            ),
            11,
        )
        self.assertEqual(
            duet._state_int_or_arg(
                None, {"timeout": "13"}, "timeout", 7,
                self.parser, "--continue",
            ),
            13,
        )

    def test_state_int_rejects_malformed_saved_value(self) -> None:
        with self.assertRaises(SystemExit), \
                contextlib.redirect_stderr(io.StringIO()):
            duet._state_int_or_arg(
                None, {"timeout": "not-an-int"}, "timeout", 7,
                self.parser, "--continue",
            )

    def test_state_str_prefers_cli_and_rejects_non_string_state(self) -> None:
        self.assertEqual(
            duet._state_str_or_arg(
                "plan", {"permission_mode": 42}, "permission_mode",
                duet.DEFAULT_PERMISSION_MODE, self.parser, "--continue",
            ),
            "plan",
        )
        with self.assertRaises(SystemExit), \
                contextlib.redirect_stderr(io.StringIO()):
            duet._state_str_or_arg(
                None, {"permission_mode": 42}, "permission_mode",
                duet.DEFAULT_PERMISSION_MODE, self.parser, "--continue",
            )

    def test_state_list_prefers_cli_and_rejects_non_list_state(self) -> None:
        self.assertEqual(
            duet._state_list_or_arg(
                ["fresh"], {"add_dirs": "not-a-list"}, "add_dirs",
                self.parser, "--continue",
            ),
            ["fresh"],
        )
        with self.assertRaises(SystemExit), \
                contextlib.redirect_stderr(io.StringIO()):
            duet._state_list_or_arg(
                None, {"add_dirs": "not-a-list"}, "add_dirs",
                self.parser, "--continue",
            )

    def test_authority_widening_state_requires_trust(self) -> None:
        args = duet.argparse.Namespace(
            verify_cmd=None,
            trust_state=False,
            dry_run=False,
            sandbox=None,
            permission_mode=None,
            add_dirs=None,
        )
        with self.assertRaises(SystemExit), \
                contextlib.redirect_stderr(io.StringIO()):
            duet._guard_continue_state_replay(
                {}, [], args, self.parser,
                sandbox="danger-full-access",
                permission_mode="bypassPermissions",
                add_dirs=["/"],
            )

    def test_safe_or_explicit_authority_values_do_not_require_trust(self) -> None:
        safe_args = duet.argparse.Namespace(
            verify_cmd=None,
            trust_state=False,
            dry_run=False,
            sandbox=None,
            permission_mode=None,
            add_dirs=None,
        )
        duet._guard_continue_state_replay(
            {}, [], safe_args, self.parser,
            sandbox="read-only",
            permission_mode="plan",
            add_dirs=[],
        )
        override_args = duet.argparse.Namespace(
            verify_cmd=None,
            trust_state=False,
            dry_run=False,
            sandbox="workspace-write",
            permission_mode="acceptEdits",
            add_dirs=["fresh"],
        )
        duet._guard_continue_state_replay(
            {}, [], override_args, self.parser,
            sandbox="workspace-write",
            permission_mode="acceptEdits",
            add_dirs=["fresh"],
        )


# ---------- status helpers ----------


class TestStatusHelpers(unittest.TestCase):
    def test_debate_reports_the_shorter_budget_without_changing_the_configured_timeout(self):
        with tempfile.TemporaryDirectory() as root:
            run = pathlib.Path(root)
            (run / "state.json").write_text(json.dumps({
                "mode": "debate", "phase": "turn_running", "per_turn_timeout": 900,
                "active_budget_seconds": 4,
            }))
            (run / "turn-03-proposer.pid").write_text(str(os.getpid()))
            status = duet.build_run_status(root)
        self.assertEqual(status["per_turn_timeout"], 900)
        self.assertEqual(status["active_turn"]["budget_seconds"], 4)
        self.assertLessEqual(status["active_turn"]["remaining_seconds"], 4)

    def test_positive_int_or_none_is_strict(self) -> None:
        self.assertEqual(duet._positive_int_or_none(42), 42)
        for value in (None, "42", True, False, 0, -1, 1.0):
            with self.subTest(value=value):
                self.assertIsNone(duet._positive_int_or_none(value))

    def test_coerce_pid_accepts_positive_integers_only(self) -> None:
        self.assertEqual(duet._coerce_pid(42), 42)
        self.assertEqual(duet._coerce_pid("42"), 42)
        self.assertEqual(duet._coerce_pid(42.0), 42)
        for value in (None, "bad", True, False, 0, -1, 1.5):
            with self.subTest(value=value):
                self.assertIsNone(duet._coerce_pid(value))

    def test_status_safe_reports_traceback_and_returns_three(self) -> None:
        stderr = io.StringIO()
        with mock.patch.object(
                duet, "print_run_status", side_effect=RuntimeError("boom")), \
                contextlib.redirect_stderr(stderr):
            rc = duet.print_run_status_safe("run")

        self.assertEqual(rc, 3)
        self.assertIn("status failed (RuntimeError): boom", stderr.getvalue())
        self.assertIn("Traceback (most recent call last)", stderr.getvalue())

    def test_tool_denial_total_accepts_only_name_to_count_maps(self) -> None:
        self.assertEqual(duet.tool_denial_total({"Bash": 2, "Read": 1}), 3)
        self.assertEqual(duet.tool_denial_total({}), 0)
        self.assertEqual(duet.tool_denial_total({"Bash": duet.TOOL_DENIAL_MAX_COUNT}),
                         duet.TOOL_DENIAL_MAX_COUNT)
        for value in (None, 3, "3", [1], {"Bash": True}, {"Bash": "2"},
                      {"Bash": -1}, {"Bash": 1.0}, {1: 1}, {"Bash": 1, "Read": None},
                      {"Bash": duet.TOOL_DENIAL_MAX_COUNT + 1}):
            with self.subTest(value=value):
                self.assertIsNone(duet.tool_denial_total(value))

    def test_history_tool_denial_total_skips_unknown_turns(self) -> None:
        history = [{"tool_denials": {"Bash": 2}}, {"turn": 2},
                   {"tool_denials": {"Bash": "x"}}, "bad", {"tool_denials": {}}]
        self.assertEqual(duet.history_tool_denial_total(history), 2)
        self.assertIsNone(duet.history_tool_denial_total([{"turn": 1}]))
        self.assertIsNone(duet.history_tool_denial_total("not a list"))


# ---------- Claude tool denials ----------


class TestClaudeToolDenials(unittest.TestCase):
    SECRET = "TOKEN=do-not-keep"

    def test_names_are_counted_and_tool_input_is_discarded(self) -> None:
        payload = {"permission_denials": [
            {"tool_name": "Bash", "tool_use_id": "x1",
             "tool_input": {"command": f"curl -H '{self.SECRET}' example.test"}},
            {"tool_name": "Bash", "tool_input": {"command": "node -e 1"}},
            {"tool_name": "Read", "tool_input": {"file_path": f"/home/{self.SECRET}"}},
        ]}
        denials = duet.parse_claude_tool_denials(payload)
        self.assertEqual(denials, {"Bash": 2, "Read": 1})

    def test_absent_or_non_list_field_is_unknown_and_empty_list_is_known(self) -> None:
        self.assertEqual(duet.parse_claude_tool_denials({"permission_denials": []}), {})
        for payload in ({}, {"permission_denials": None}, {"permission_denials": {}},
                        {"permission_denials": "Bash"}, [], "text", None):
            with self.subTest(payload=payload):
                self.assertIsNone(duet.parse_claude_tool_denials(payload))

    def test_malformed_and_unsafe_names_count_as_other(self) -> None:
        entries = ["Bash", {}, {"tool_name": 7}, {"tool_name": ""},
                   {"tool_name": "rm -rf /"}, {"tool_name": "Bash;id"},
                   {"tool_name": "x" * 65}, {"tool_name": "mcp__srv__tool"}]
        denials = duet.parse_claude_tool_denials({"permission_denials": entries})
        self.assertEqual(denials, {duet.TOOL_DENIAL_OTHER: 7, "mcp__srv__tool": 1})

    def test_distinct_names_are_capped(self) -> None:
        entries = [{"tool_name": f"Tool{i}"} for i in range(12)]
        denials = duet.parse_claude_tool_denials({"permission_denials": entries})
        named = set(denials) - {duet.TOOL_DENIAL_OTHER}
        self.assertEqual(len(named), duet.TOOL_DENIAL_MAX_NAMES)
        self.assertEqual(denials[duet.TOOL_DENIAL_OTHER], 4)
        self.assertEqual(sum(denials.values()), 12)

    def test_call_claude_records_denials_for_the_loop(self) -> None:
        output = json.dumps({"result": "ok", "session_id": "sid", "permission_denials": [
            {"tool_name": "Bash", "tool_input": {"command": self.SECRET}}]})
        agent = duet.Agent(name="claude-lead", backend="claude", role="reviewer")
        with mock.patch.object(duet, "_run", return_value=(0, output, "")):
            duet.call_claude(agent, "sys", "msg", _ROOT, "acceptEdits", 60, dry=False)
        self.assertEqual(agent.last_tool_denials, {"Bash": 1})

        without = json.dumps({"result": "ok", "session_id": "sid"})
        with mock.patch.object(duet, "_run", return_value=(0, without, "")):
            duet.call_claude(agent, "sys", "msg", _ROOT, "acceptEdits", 60, dry=False)
        self.assertIsNone(agent.last_tool_denials)

    def test_call_agent_resets_stale_denials(self) -> None:
        agent = duet.Agent(name="claude-lead", backend="claude", role="reviewer")
        agent.last_tool_denials = {"Bash": 3}
        cfg = duet.DuetConfig(cwd=_ROOT, runs_dir=_ROOT / "runs", task="x",
                              agents=[agent, duet.Agent("codex-partner", "codex")],
                              dry_run=True, metrics_enabled=False)
        duet.call_agent(agent, "msg", cfg, first_turn_for_agent=True)
        self.assertIsNone(agent.last_tool_denials)

    def test_note_format_and_order(self) -> None:
        note = duet.format_tool_denial_note("claude-lead", {"Read": 1, "Bash": 2})
        self.assertEqual(
            note,
            "[duet] note: claude-lead was denied 3 tool call(s) this turn "
            "(Bash×2, Read×1). Checks that needed them did not run; treat "
            "dependent claims as unverified.",
        )
        self.assertIsNone(duet.format_tool_denial_note("claude-lead", {}))
        self.assertIsNone(duet.format_tool_denial_note("claude-lead", None))

    def test_note_is_only_appended_after_a_successful_call(self) -> None:
        agent = duet.Agent(name="claude-lead", backend="claude", role="reviewer")
        agent.last_tool_denials = {"Bash": 1}
        reply, denials = duet._append_tool_denial_note("text", agent, True)
        self.assertTrue(reply.startswith("text\n\n[duet] note: claude-lead"))
        self.assertEqual(denials, {"Bash": 1})
        self.assertEqual(duet._append_tool_denial_note("text", agent, False),
                         ("text", None))
        agent.last_tool_denials = {}
        self.assertEqual(duet._append_tool_denial_note("text", agent, True),
                         ("text", {}))


# ---------- review evidence prompts ----------


class TestReviewEvidencePrompts(unittest.TestCase):
    def test_convergence_instruction_requires_named_checks(self) -> None:
        text = duet.CONVERGENCE_INSTRUCTION
        self.assertIn("A bare sentinel without that rationale is ignored.", text)
        self.assertIn("name each check that you or your partner ran, who ran it", text)
        self.assertIn("no one ran with its command and result shown in this "
                      "conversation", text)
        self.assertIn("treat it as unverified", text)
        self.assertIn("correct, fast, or safe does not support convergence", text)

    def test_convergence_instruction_explains_candidate_binding(self) -> None:
        text = duet.CONVERGENCE_INSTRUCTION
        self.assertIn("An approval covers the candidate files as they are at the "
                      "end of your turn.", text)
        self.assertIn("If you change a file after your partner approved, your partner "
                      "must approve the changed files before the loop stops.", text)

    def test_reviewer_roles_share_the_evidence_instruction(self) -> None:
        shared = duet.REVIEWER_EVIDENCE_INSTRUCTION
        self.assertIn("inputs that should fail", shared)
        self.assertIn("large inputs where cost can grow", shared)
        self.assertIn("paste the command and its output", shared)
        for role in ("reviewer", "triage-reviewer"):
            self.assertIn(shared, duet.ROLE_PROMPTS[role])
        for role in ("planner", "coder"):
            self.assertNotIn(shared, duet.ROLE_PROMPTS[role])


# ---------- derived access roots for worktree peers ----------


class TestWorktreeAddDirs(unittest.TestCase):
    _git = TestSetupClone._git
    _repo = TestSetupClone._repo

    def _cfg(self, cwd, worktree, add_dirs=(), lead="claude"):
        lead_agent = duet.Agent("lead", lead, role="planner")
        partner = duet.Agent("partner", "codex", role="coder")
        partner.cwd_override = worktree
        return duet.DuetConfig(
            cwd=cwd, agents=[lead_agent, partner], task="x",
            add_dirs=[pathlib.Path(d) for d in add_dirs],
        )

    def _command(self, backend, cfg, agent, first_turn=True):
        calls = []
        outputs = {
            "claude": '{"result":"ok","session_id":"sid"}',
            "gemini": '{"response":"ok","session_id":"sid"}',
            "copilot": (
                '{"type":"assistant.message","data":{"content":"ok"}}\n'
                '{"type":"result","sessionId":"sid","exitCode":0}'
            ),
        }

        def fake_run(cmd, **kwargs):
            calls.append(cmd)
            return 0, outputs[backend], ""

        call = getattr(duet, f"_call_{backend}_backend")
        with mock.patch.object(duet, "_run", fake_run), \
                contextlib.redirect_stderr(io.StringIO()):
            result = call(agent, "sys", "msg", cfg, first_turn, None, None, None)
        self.assertEqual(result, ("ok", "sid"))
        self.assertEqual(len(calls), 1)
        return calls[0]

    @staticmethod
    def _values(cmd, flag):
        return [cmd[i + 1] for i, item in enumerate(cmd) if item == flag]

    def _assert_fresh_and_resumed_access(self, backend, flag, own_roots=()):
        cfg = self._cfg(
            pathlib.Path("/repo"), pathlib.Path("/elsewhere/wt"),
            add_dirs=["/extra"], lead=backend,
        )
        agent = cfg.agents[0]
        for session_id, worktree in (
            (None, "/elsewhere/wt"), ("saved-session", "/elsewhere/next-wt"),
        ):
            with self.subTest(session_id=session_id):
                agent.session_id = session_id
                cfg.agents[1].cwd_override = pathlib.Path(worktree)
                cmd = self._command(backend, cfg, agent, first_turn=session_id is None)
                self.assertEqual(self._values(cmd, flag), [*own_roots, "/extra", worktree])
                if backend == "copilot":
                    self.assertEqual(
                        [arg for arg in cmd if arg.startswith("--resume=")],
                        [f"--resume={session_id}"] if session_id else [],
                    )
                else:
                    self.assertEqual(
                        self._values(cmd, "--resume"), [session_id] if session_id else [],
                    )
                self.assertEqual(cfg.add_dirs, [pathlib.Path("/extra")])

    def test_claude_fresh_and_resumed_worktree_access(self) -> None:
        self._assert_fresh_and_resumed_access("claude", "--add-dir", ["/repo"])

    def test_worktree_agent_gets_no_grant_for_its_own_path(self) -> None:
        cfg = self._cfg(pathlib.Path("/repo"), pathlib.Path("/elsewhere/wt"))
        cfg.agents[1].backend = "claude"
        self.assertEqual(
            self._values(self._command("claude", cfg, cfg.agents[1]), "--add-dir"),
            ["/elsewhere/wt"],
        )
        cfg.agents[0].cwd_override = pathlib.Path("/elsewhere/lead-wt")
        self.assertEqual(
            duet._agent_add_dirs(cfg.agents[1], cfg),
            [pathlib.Path("/elsewhere/lead-wt")],
        )

    def test_worktree_inside_lead_cwd_adds_no_grant(self) -> None:
        cfg = self._cfg(
            pathlib.Path("/repo"), pathlib.Path("/repo/.duet/runs/r1/wt"),
        )
        self.assertEqual(
            self._values(self._command("claude", cfg, cfg.agents[0]), "--add-dir"),
            ["/repo"],
        )

    def test_existing_roots_suppress_duplicate_grant(self) -> None:
        wt = pathlib.Path("/elsewhere/wt")
        for roots in (["/elsewhere/wt"], ["/elsewhere"]):
            with self.subTest(roots=roots):
                cfg = self._cfg(pathlib.Path("/repo"), wt, add_dirs=roots)
                self.assertEqual(
                    self._values(
                        self._command("claude", cfg, cfg.agents[0]), "--add-dir"
                    ),
                    ["/repo", *roots],
                )

    def test_unrelated_roots_keep_order_before_derived_grant(self) -> None:
        cfg = self._cfg(
            pathlib.Path("/repo"), pathlib.Path("/elsewhere/wt"),
            add_dirs=["/data", "/other"],
        )
        self.assertEqual(
            duet._agent_add_dirs(cfg.agents[0], cfg),
            [pathlib.Path("/data"), pathlib.Path("/other"),
             pathlib.Path("/elsewhere/wt")],
        )

    def test_gemini_fresh_and_resumed_worktree_access(self) -> None:
        self._assert_fresh_and_resumed_access("gemini", "--include-directories")

    def test_copilot_fresh_and_resumed_worktree_access(self) -> None:
        self._assert_fresh_and_resumed_access("copilot", "--add-dir")

    def test_derived_roots_are_never_persisted(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw).resolve()
            src = self._repo(root)
            cfg = duet.DuetConfig(
                cwd=src, runs_dir=root / "runs", task="x", max_turns=1,
                agents=[duet.Agent("lead", "claude", role="planner"),
                        duet.Agent("partner", "codex", role="coder")],
                dry_run=True, metrics_enabled=False,
                worktree=True, worktree_root=root / "trees",
            )
            with mock.patch.object(duet, "_register_run_in_home_index"), \
                    contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(io.StringIO()):
                state = duet.run_duet(cfg)
            saved = json.loads(
                next((root / "runs").glob("*/state.json")).read_text(encoding="utf-8")
            )
            self.assertEqual(cfg.add_dirs, [])
            self.assertEqual(state["add_dirs"], [])
            self.assertEqual(saved["add_dirs"], [])
            self.assertEqual(
                duet._agent_add_dirs(cfg.agents[0], cfg),
                [cfg.agents[1].cwd_override],
            )

    def test_continue_rederives_grant_without_trust_state(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = pathlib.Path(raw).resolve()
            src = self._repo(root)
            wt = duet.setup_worktree(src, "duet/r1", root / "trees" / "r1")
            prior = root / "prior"
            prior.mkdir()
            cfg = duet.DuetConfig(
                cwd=src, task="x", agents=[duet.Agent("lead", "claude"),
                                           duet.Agent("partner", "codex")],
            )
            state = duet._build_run_state(
                cfg, turns_used=0, history=[], finished_reason="max_turns",
                transcript_path=prior / "transcript.md",
                recap_path=prior / "recap.md", wt_path=wt, wt_branch="duet/r1",
            )
            self.assertEqual(state["add_dirs"], [])
            duet._write_run_state(prior / "state.json", state)
            parser = duet._build_arg_parser()
            args = parser.parse_args(["--continue", str(prior)])
            with contextlib.redirect_stderr(io.StringIO()):
                continued = duet.build_continue_config(str(prior), args, parser, {})
            self.assertFalse(args.trust_state)
            self.assertEqual(continued.add_dirs, [])
            with contextlib.redirect_stdout(io.StringIO()):
                duet._setup_run_worktree(continued, "r2", root / "runs")
            self.assertEqual(continued.agents[1].cwd_override, wt)
            self.assertEqual(duet._agent_add_dirs(continued.agents[0], continued), [wt])
            self.assertEqual(continued.add_dirs, [])


# ---------- normalize_verify_cmd ----------


class TestNormalizeVerifyCmd(unittest.TestCase):
    def setUp(self) -> None:
        self.parser = duet.argparse.ArgumentParser()

    def test_none_passes_through(self) -> None:
        self.assertIsNone(duet.normalize_verify_cmd(None, self.parser))

    def test_strips_surrounding_whitespace(self) -> None:
        self.assertEqual(
            duet.normalize_verify_cmd("  make test  ", self.parser), "make test")

    def test_empty_string_errors(self) -> None:
        # parser.error prints usage to stderr before exiting; swallow it so the
        # test log stays clean.
        with self.assertRaises(SystemExit), \
                contextlib.redirect_stderr(io.StringIO()):
            duet.normalize_verify_cmd("   ", self.parser)

    def test_non_string_errors(self) -> None:
        with self.assertRaises(SystemExit), \
                contextlib.redirect_stderr(io.StringIO()):
            duet.normalize_verify_cmd(123, self.parser)


class TestChildProcessIO(unittest.TestCase):
    def test_drains_large_stdin_and_concurrent_output(self) -> None:
        message = "α" * (240 * 1024)
        script = (
            "import os, sys; "
            "os.write(2, b'line\\r\\n' * 20000 + b'last:\\xff'); "
            "sys.stdout.buffer.write(sys.stdin.buffer.read())"
        )
        with tempfile.TemporaryDirectory() as temp:
            cwd = pathlib.Path(temp)
            log_path = cwd / "stderr.log"
            rc, stdout, stderr = duet._run([sys.executable, "-c", script],
                                            cwd=cwd, stdin=message, timeout=5,
                                            stderr_log_path=log_path)
            self.assertEqual(rc, 0)
            self.assertEqual(stdout, message)
            self.assertEqual(stderr, "line\n" * 20000 + "last:�")
            self.assertTrue(log_path.read_text().endswith(stderr))

    def test_timeout_remains_armed_when_child_does_not_read_stdin(self) -> None:
        script = "import time; print('ready', flush=True); time.sleep(10)"
        with tempfile.TemporaryDirectory() as temp:
            cwd = pathlib.Path(temp)
            pid_path = cwd / "turn.pid"
            rc, stdout, stderr = duet._run([sys.executable, "-c", script],
                                            cwd=cwd, stdin="x" * 400_000, timeout=0.5,
                                            pid_file_path=pid_path)
            self.assertEqual((rc, stdout), (124, "ready\n"))
            self.assertIn("TIMEOUT", stderr)
            self.assertFalse(pid_path.exists())

    def test_child_deadline_survives_blocked_sidecar_write(self) -> None:
        class SlowLog(io.StringIO):
            content = ""
            stalled = False

            def write(self, text):
                if text == "ready\n":
                    self.stalled = True
                    time.sleep(0.85)
                return super().write(text)

            def close(self):
                self.content = self.getvalue()
                super().close()

        script = (
            "import pathlib, sys, time; "
            "print('ready', file=sys.stderr, flush=True); "
            "time.sleep(.6); pathlib.Path('too-late').touch()"
        )
        log = SlowLog()
        with tempfile.TemporaryDirectory() as temp:
            cwd = pathlib.Path(temp)
            with mock.patch.object(duet, "open", return_value=log, create=True):
                rc, _, stderr = duet._run([sys.executable, "-c", script], cwd=cwd,
                                          stdin=None, timeout=0.35, stderr_log_path=cwd / "stderr.log")
            self.assertTrue(log.stalled)
            self.assertEqual(rc, 124)
            self.assertFalse((cwd / "too-late").exists())
            self.assertIn("ready\n", stderr)
            self.assertTrue(log.content.endswith("ready\n"))

    def test_full_terminal_preserves_deadline_capture_and_stderr_flags(self) -> None:
        master, slave = pty.openpty()
        try:
            with os.fdopen(slave, "w", encoding="utf-8") as original, \
                    os.fdopen(os.dup(original.fileno()), "w", encoding="utf-8") as alias, \
                    tempfile.TemporaryDirectory() as temp:
                cwd = pathlib.Path(temp)
                flags = fcntl.fcntl(alias.fileno(), fcntl.F_GETFL)
                helper = """\nimport contextlib, fcntl, os, pathlib, sys, threading
import duet
with os.fdopen(int(sys.argv[1]), "w", encoding="utf-8") as tty:
    flags = fcntl.fcntl(tty.fileno(), fcntl.F_GETFL)
    with contextlib.redirect_stderr(tty):
        result = duet._run(
            [sys.executable, "-c", sys.argv[2]], cwd=pathlib.Path.cwd(),
            stdin=None, timeout=.4, stderr_log_path=pathlib.Path("trace.log"),
            mirror_stdout=True, live_prefix="prefix ",
        )
    assert result[0] == 124, result[0]
    assert result[1] == "stdout record\\n"
    assert result[2].startswith("stderr record\\n" * 8000)
    assert pathlib.Path("trace.log").read_text().endswith("stderr record\\n" * 8000)
    assert not pathlib.Path("too-late").exists()
    assert fcntl.fcntl(tty.fileno(), fcntl.F_GETFL) == flags
    assert not any(t.name == "duet-child-deadline" for t in threading.enumerate())
"""
                script = (
                    "import pathlib, sys, time; print('stdout record', flush=True); "
                    "time.sleep(.05); sys.stderr.write('stderr record\\n' * 8000); sys.stderr.flush(); "
                    "time.sleep(.7); pathlib.Path('too-late').touch()"
                )
                subprocess.run([sys.executable, "-c", helper, str(alias.fileno()), script],
                               cwd=cwd, env={**os.environ, "PYTHONPATH": str(_ROOT)},
                               pass_fds=(alias.fileno(),), check=True, timeout=5)
                self.assertEqual(fcntl.fcntl(original.fileno(), fcntl.F_GETFL), flags)
                os.set_blocking(master, False)
                self.assertIn(b"prefix stdout record", os.read(master, 65536))
        finally:
            os.close(master)

    def test_stop_waits_for_watcher_to_publish_exit(self) -> None:
        poll_started = threading.Event()
        publish_exit = threading.Event()
        stop_started = threading.Event()
        stop_returned = threading.Event()
        proc = mock.Mock(returncode=None)

        def poll():
            poll_started.set()
            if not publish_exit.wait(3):
                raise AssertionError("test did not release the watcher")
            proc.returncode = 0
            return proc.returncode

        def stop():
            stop_started.set()
            duet._signal_proc_tree(proc, signal.SIGKILL)
            stop_returned.set()

        proc.poll.side_effect = poll
        deadline = duet._ChildDeadline(proc, time.monotonic() + 60)
        watcher = threading.Thread(target=deadline.watch)
        stopper = threading.Thread(target=stop)
        duet._register_proc(proc, watched=True)
        with mock.patch.object(duet.os, "killpg") as killpg:
            try:
                watcher.start()
                self.assertTrue(poll_started.wait(3))
                stopper.start()
                self.assertTrue(stop_started.wait(3))
                self.assertFalse(stop_returned.wait(0.05))
            finally:
                publish_exit.set()
                watcher.join(timeout=3)
                if stopper.ident is not None:
                    stopper.join(timeout=3)
                duet._unregister_proc(proc)
            self.assertTrue(stop_returned.is_set())
            self.assertTrue(deadline.finished.is_set())
            self.assertIsNone(deadline.error)
            killpg.assert_not_called()

    def test_fast_non_terminal_call_joins_deadline_worker(self) -> None:
        with tempfile.TemporaryDirectory() as temp, contextlib.redirect_stderr(io.StringIO()) as stderr:
            rc, out, err = duet._run([sys.executable, "-c", "print('ok')"],
                                     cwd=pathlib.Path(temp), stdin=None, timeout=60,
                                     mirror_stdout=True)
        self.assertEqual((rc, out, err), (0, "ok\n", ""))
        self.assertEqual(stderr.getvalue(), "")
        self.assertFalse(any(thread.name == "duet-child-deadline" for thread in threading.enumerate()))

    def test_captures_delayed_descendant_output_within_drain_window(self) -> None:
        grandchild = """
import os, sys, time
while os.getppid() == int(sys.argv[1]):
    time.sleep(0.005)
time.sleep(0.08)
print("trailing output", flush=True)
print("trailing diagnostic", file=sys.stderr, flush=True)
"""
        script = (
            "import os, subprocess, sys; print('initial output', flush=True); "
            "subprocess.Popen([sys.executable, '-c', sys.argv[1], str(os.getpid())])"
        )
        with tempfile.TemporaryDirectory() as temp:
            cwd = pathlib.Path(temp)
            log_path = cwd / "stderr.log"
            rc, stdout, stderr = duet._run([sys.executable, "-c", script, grandchild],
                                            cwd=cwd, stdin=None, timeout=5,
                                            stderr_log_path=log_path)
            self.assertEqual((rc, stdout, stderr),
                             (0, "initial output\ntrailing output\n", "trailing diagnostic\n"))
            self.assertTrue(log_path.read_text().endswith(stderr))

    def test_post_exit_drain_keeps_buffered_output_after_slow_sidecar_write(self) -> None:
        stdout_fd, stdout_writer = os.pipe()
        stderr_fd, stderr_writer = os.pipe()
        self.addCleanup(os.close, stdout_writer)
        self.addCleanup(os.close, stderr_writer)
        now = 0.0
        reply = '{"ok":true}\n'

        def write_sidecar(text):
            nonlocal now
            if text == "diagnostic\n":
                os.write(stdout_writer, reply.encode("utf-8"))
                os.write(stderr_writer, b"queued diagnostic\n")
                now += duet._CHILD_DRAIN_TIMEOUT + 1

        def mirror_output(_terminal, text):
            if text == reply:
                os.write(stdout_writer, b"late output\n")
                os.write(stderr_writer, b"late diagnostic\n")

        log = mock.Mock()
        log.write.side_effect = write_sidecar
        stdout = duet._ChildOutput(1, "")
        stderr = duet._ChildOutput(None, "", log)
        finished = threading.Event()
        finished.set()
        os.write(stderr_writer, b"diagnostic\n")
        with os.fdopen(stdout_fd, "rb") as stdout_pipe, os.fdopen(stderr_fd, "rb") as stderr_pipe:
            proc = mock.Mock(stdin=io.BytesIO(), stdout=stdout_pipe, stderr=stderr_pipe)
            with mock.patch.object(duet.time, "monotonic", side_effect=lambda: now), \
                    mock.patch.object(duet, "_mirror_child_output", side_effect=mirror_output):
                duet._pump_child_io(proc, None, finished, stdout, stderr)

        self.assertEqual("".join(stdout.chunks), reply)
        self.assertEqual("".join(stderr.chunks), "diagnostic\nqueued diagnostic\n")
        log.write.assert_any_call("queued diagnostic\n")

    def test_detached_pipe_holder_cannot_write_after_run_returns(self) -> None:
        grandchild = """
import os, pathlib, sys, time
time.sleep(0.7)
try:
    os.write(2, b"late-output")
except BrokenPipeError:
    pass
pathlib.Path("done").touch()
"""
        script = (
            "import subprocess, sys; print('initial output', flush=True); "
            "subprocess.Popen([sys.executable, '-c', sys.argv[1]], start_new_session=True)"
        )
        with tempfile.TemporaryDirectory() as temp:
            cwd = pathlib.Path(temp)
            log_path = cwd / "stderr.log"
            rc, stdout, stderr = duet._run([sys.executable, "-c", script, grandchild],
                                            cwd=cwd, stdin=None, timeout=5,
                                            stderr_log_path=log_path)
            marker = cwd / "done"
            self.assertFalse(marker.exists())
            self.assertEqual((rc, stdout, stderr), (0, "initial output\n", ""))
            log = log_path.read_text()
            deadline = time.monotonic() + 3
            while not marker.exists() and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertTrue(marker.exists())
            self.assertEqual(log_path.read_text(), log)


if __name__ == "__main__":
    unittest.main()
