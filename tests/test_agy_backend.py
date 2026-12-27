"""Antigravity CLI adapter contracts without provider requests."""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import duet


CONVERSATION = "fe2044f3-0cc0-42a1-8d16-4f3dc80e6200"
OTHER_CONVERSATION = "bdd84f52-47d1-4461-a201-45047edbbdfa"


def native_result(**overrides):
    result = {"status": "SUCCESS", "response": "peer reply\n",
              "conversation_id": CONVERSATION}
    result.update(overrides)
    return 0, result, ""


def native_stream(profile_name, result, model=None, step_updates=()):
    events = [{"event": "init", "init": {"agent": profile_name, "model": model}}]
    if step_updates:
        events.extend({"event": "step_update", "step_update": update} for update in step_updates)
    else:
        events.append({"event": "step_update", "step_update": {"text_delta": "ignored trace"}})
    events.append({"event": "result", "result": result})
    return "\n".join(json.dumps(event) for event in events)


def mock_native_run(result, *, version="1.5.24", model=None, step_updates=(), on_prompt=None):
    def run(command, **kwargs):
        if command == ["agy", "--version"]:
            return 0, version, ""
        if on_prompt is not None:
            on_prompt(command, **kwargs)
        if isinstance(result, BaseException):
            raise result
        rc, output, stderr = result
        if isinstance(output, dict):
            profile_name = command[command.index("--agent") + 1]
            output = native_stream(profile_name, output, model, step_updates=step_updates)
        return rc, output, stderr

    return mock.patch.object(duet, "_run", side_effect=run)


class AgyBackendTests(unittest.TestCase):
    def test_decision_turns_do_not_grant_file_access_or_peer_directories(self):
        self.cfg.debate = duet.DebatePolicy(900, 0)
        self.cfg.permission_mode = "plan"
        self.agent.name = "challenger"
        self.agent.role = "reviewer"
        self.agent.read_only = True
        self.other.cwd_override = self.cwd / "other"

        def capture(command, **kwargs):
            root = pathlib.Path(command[command.index("--add-dir") + 1])
            name = command[command.index("--agent") + 1]
            profile = (root / ".agents" / "agents" / f"{name}.md").read_text()
            self.assertIn("tools: []", profile)
            self.assertIn("inheritMcp: false", profile)
            self.assertEqual(command.count("--add-dir"), 1)
            self.assertNotIn(str(self.cwd), kwargs["stdin"])
            self.assertIn("--disable-slash-commands", command)

        with mock_native_run(native_result(), on_prompt=capture):
            self.call()
            self.call(first_turn=False)

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = pathlib.Path(directory.name)
        self.cwd = root / "checkout"
        self.home = root / "home"
        self.cwd.mkdir()
        self.home.mkdir()
        home_patch = mock.patch.object(pathlib.Path, "home", return_value=self.home)
        home_patch.start()
        self.addCleanup(home_patch.stop)
        self.receipts = self.home / ".duet" / "agy-sessions"
        self.agent = duet.Agent(name="agy-coder", backend="agy", role="coder")
        self.other = duet.Agent(name="other", backend="codex")
        self.cfg = duet.DuetConfig(cwd=self.cwd, agents=[self.other, self.agent])

    def call(self, message="private peer message", *, first_turn=True, turn_label="1"):
        return duet.call_agent(self.agent, message, self.cfg, first_turn,
                               run_dir=self.cwd, turn_label=turn_label)

    def test_native_command_reapplies_private_profile_and_pins_resume(self):
        self.agent.model = "Gemini 4 Neon"
        self.agent.reasoning_effort = "low"
        self.agent.cwd_override = self.cwd / "coder-worktree"
        self.other.cwd_override = self.cwd / "peer-worktree"
        extra_root = self.cwd / "reference"
        self.cfg.add_dirs = [extra_root]
        profiles = []
        message = "private payload " * 65536

        def capture(command, **kwargs):
            profile = pathlib.Path(command[command.index("--add-dir") + 1])
            name = command[command.index("--agent") + 1]
            definition = (profile / ".agents" / "agents" / f"{name}.md").read_text()
            profiles.append((profile, name))
            self.assertEqual(profile.stat().st_mode & 0o777, 0o700)
            self.assertIn("mainAgent: true\n", definition)
            self.assertIn("subagent: false\n", definition)
            self.assertIn("excludeDefaultComponents: true\n", definition)
            self.assertIn("inheritMcp: false\n", definition)
            self.assertIn("inheritCustomizations: false\n", definition)
            self.assertIn('tools: ["read_file", "write_file", "edit_file", "run_command"]', definition)
            self.assertIn(str(extra_root), command)
            self.assertIn(str(self.other.cwd_override), command)
            self.assertIn("--disable-slash-commands", command)
            self.assertNotIn("--dangerously-skip-permissions", command)
            self.assertNotIn("--continue", command)
            self.assertNotIn("--mode", command)
            self.assertEqual(command[command.index("--model") + 1], "Gemini 4 Neon")
            self.assertEqual(command[command.index("--effort") + 1], "low")
            self.assertNotIn("private payload", " ".join(command))
            self.assertNotIn("private payload", definition)
            prompt = json.loads(kwargs["stdin"])["message"]["content"]
            self.assertTrue(prompt.endswith(message))
            self.assertIn(f"Working directory: {str(self.agent.cwd_override.resolve())!r}", prompt)
            self.assertIn("Use absolute paths in tool calls.", prompt)
            self.assertTrue(kwargs["redact_command"])
            self.assertEqual(kwargs["cwd"], self.agent.cwd_override.resolve())
            if len(profiles) == 1:
                self.assertNotIn("--conversation", command)
            else:
                self.assertEqual(command[command.index("--conversation") + 1], CONVERSATION)
                self.assertEqual(kwargs["stderr_log_path"], self.cwd / "turn-forced-agy-coder.stderr.log")
                self.assertEqual(kwargs["pid_file_path"], self.cwd / "turn-forced-agy-coder.pid")

        environment = dict(os.environ)
        with mock_native_run(native_result(), on_prompt=capture):
            self.assertEqual(self.call(message=message), "peer reply\n")
            self.assertEqual(self.agent.session_id, CONVERSATION)
            self.assertEqual(self.call(message=message, first_turn=False, turn_label="forced"), "peer reply\n")
        self.assertEqual(dict(os.environ), environment)
        self.assertEqual(profiles[0][1], profiles[1][1])
        self.assertNotEqual(profiles[0][0], profiles[1][0])
        self.assertTrue(all(not path.exists() for path, _ in profiles))

    def test_plan_selects_read_tool_and_keeps_native_defaults_for_model_and_effort(self):
        self.cfg.permission_mode = "plan"

        def capture(command, **_kwargs):
            self.assertEqual(command[command.index("--mode") + 1], "plan")
            self.assertNotIn("--model", command)
            self.assertNotIn("--effort", command)
            root = pathlib.Path(command[command.index("--add-dir") + 1])
            definition, = (root / ".agents" / "agents").glob("*.md")
            self.assertIn('tools: ["read_file"]\n', definition.read_text())

        with mock_native_run(native_result(), on_prompt=capture):
            self.call()

    def test_adapter_rejects_non_success_results_without_adopting_session(self):
        cases = (
            ((0, "not JSON", ""), "valid JSON"),
            ((0, "[]", ""), "must be an object"),
            (native_result(status="ERROR", error="native failure"), "native failure"),
            (native_result(status="WAITING"), "failed turn"),
            (native_result(error="unexpected native error"), "failed turn"),
            (native_result(conversation_id="latest"), "valid conversation_id"),
            (native_result(conversation_id=None), "valid conversation_id"),
            (native_result(response=" \n"), "no assistant response"),
            (native_result(response={"text": "reply"}), "no assistant response"),
            ((1, "", "authentication required"), "authentication required"),
        )
        for result, message in cases:
            with self.subTest(message=message), mock_native_run(result):
                with self.assertRaisesRegex(duet.AgentRunError, message) as raised:
                    self.call()
                self.assertEqual(raised.exception.finished_reason, duet.FINISHED_AGENT_ERROR)
                self.assertIsNone(self.agent.session_id)

    def test_resume_rejects_changed_conversation_id(self):
        with mock_native_run(native_result()):
            self.call()
        with mock_native_run(native_result(conversation_id=OTHER_CONVERSATION)):
            with self.assertRaisesRegex(duet.AgentRunError, "changed its pinned conversation_id"):
                self.call(first_turn=False)
        self.assertEqual(self.agent.session_id, CONVERSATION)

    def test_resume_restores_profile_and_refuses_a_different_plan_scope(self):
        self.cfg.permission_mode = "plan"
        with mock_native_run(native_result()):
            self.call()
        state = {"agents": [duet.agent_state(agent) for agent in self.cfg.agents]}
        self.cfg.agents = duet._agents_from_state(state, argparse.ArgumentParser(), "--continue")
        self.agent = self.cfg.agents[1]
        duet.validate_config(self.cfg)
        with mock_native_run(native_result()):
            self.assertEqual(self.call(first_turn=False), "peer reply\n")
        self.cfg.permission_mode = "default"
        with mock.patch.object(duet, "_run") as run:
            with self.assertRaisesRegex(SystemExit, "original plan setting"):
                duet.validate_config(self.cfg)
            run.assert_not_called()

    def test_read_only_agent_gets_plan_profile_and_resumes_from_an_edit_run(self):
        self.agent.role = "reviewer"
        self.agent.read_only = True
        self.cfg.permission_mode = "acceptEdits"

        def capture(command, **_kwargs):
            self.assertEqual(command[command.index("--mode") + 1], "plan")
            root = pathlib.Path(command[command.index("--add-dir") + 1])
            definition, = (root / ".agents" / "agents").glob("*.md")
            self.assertIn('tools: ["read_file"]\n', definition.read_text())

        duet.validate_config(self.cfg)
        with mock_native_run(native_result(), on_prompt=capture):
            self.call()
        state = json.loads(json.dumps(
            {"agents": [duet.agent_state(agent) for agent in self.cfg.agents]}))
        self.cfg.agents = duet._agents_from_state(state, argparse.ArgumentParser(), "--continue")
        self.agent = self.cfg.agents[1]
        duet.validate_config(self.cfg)
        with mock_native_run(native_result(), on_prompt=capture):
            self.assertEqual(self.call(first_turn=False), "peer reply\n")

    def test_read_only_does_not_hide_an_invalid_permission_mode(self):
        self.agent.role = "reviewer"
        self.agent.read_only = True
        self.cfg.permission_mode = "acceptEdit"
        with self.assertRaisesRegex(SystemExit, "Antigravity permission_mode must be"):
            duet.validate_config(self.cfg)

    def test_restored_scope_must_match_local_receipt_at_config_and_dispatch(self):
        self.cfg.permission_mode = "plan"
        with mock_native_run(native_result()):
            self.call()
        original = duet.agent_state(self.agent)
        for changes, error in (
            ({"plan": False}, "matching local Duet conversation receipt"),
            ({"conversation_id": OTHER_CONVERSATION}, "readable local Duet conversation receipt"),
        ):
            with self.subTest(changes=changes), mock.patch.object(duet, "_run") as run:
                profile = {**original["agy_profile"], **changes}
                changed = dict(original, agy_profile=profile, session_id=profile["conversation_id"])
                state = {"agents": [duet.agent_state(self.other), changed]}
                self.cfg.agents = duet._agents_from_state(state, argparse.ArgumentParser(), "--continue")
                self.agent = self.cfg.agents[1]
                self.cfg.permission_mode = "plan" if profile["plan"] else "default"
                with self.assertRaisesRegex(SystemExit, error):
                    duet.validate_config(self.cfg)
                with self.assertRaisesRegex(duet.AgentRunError, error):
                    self.call(first_turn=False)
                run.assert_not_called()

    def test_native_session_receipt_is_private_and_never_replaced(self):
        with mock_native_run(native_result()):
            self.call()
        receipt = self.receipts / f"{CONVERSATION}.json"
        original = receipt.read_bytes()
        self.assertEqual(self.receipts.stat().st_mode & 0o777, 0o700)
        self.assertEqual(receipt.stat().st_mode & 0o777, 0o400)
        self.assertEqual(set(json.loads(original)), {"schema", "name", "plan"})
        self.agent = duet.Agent(name="fresh", backend="agy")
        self.cfg.agents[1] = self.agent
        with mock_native_run(native_result()):
            with self.assertRaisesRegex(duet.AgentRunError, "conversation ID Duet has already recorded"):
                self.call()
        self.assertIsNone(self.agent.session_id)
        self.assertEqual(receipt.read_bytes(), original)

    def test_first_run_creates_receipt_with_group_writable_umask(self):
        self._assert_first_run_receipt(self.cwd / "runs")

    def test_first_run_with_alternate_home_directory_case(self):
        alternate = self.home / ".DUET"
        self._assert_first_run_receipt(alternate / "runs")

        expected_mode = 0o700 if alternate.samefile(self.receipts.parent) else 0o775
        self.assertEqual(alternate.stat().st_mode & 0o777, expected_mode)

    def _assert_first_run_receipt(self, runs_dir):
        self.cfg.task = "Review the checkout"
        self.cfg.runs_dir = runs_dir
        self.cfg.max_turns = 1
        self.cfg.metrics_enabled = False
        self.assertFalse(self.receipts.parent.exists())

        previous_umask = os.umask(0o002)
        try:
            with mock_native_run(native_result()) as run, \
                    mock.patch.object(duet.signal, "signal"), \
                    mock.patch.object(duet.sys.stdin, "isatty", return_value=False), \
                    contextlib.redirect_stdout(io.StringIO()), \
                    contextlib.redirect_stderr(io.StringIO()):
                state = duet.run_duet(self.cfg)
        finally:
            os.umask(previous_umask)

        self.assertEqual(state["finished_reason"], duet.FINISHED_MAX_TURNS, state["history"])
        self.assertEqual(run.call_count, 2)
        self.assertEqual(self.agent.session_id, CONVERSATION)
        self.assertEqual(self.receipts.parent.stat().st_mode & 0o777, 0o700)
        self.assertTrue((self.receipts / f"{CONVERSATION}.json").is_file())

    def test_resume_never_recreates_a_missing_receipt(self):
        with mock_native_run(native_result()):
            self.call()
        receipt = self.receipts / f"{CONVERSATION}.json"
        receipt.unlink()
        with mock.patch.object(duet, "_run") as run:
            with self.assertRaisesRegex(duet.AgentRunError, "readable local Duet conversation receipt"):
                self.call(first_turn=False)
            run.assert_not_called()
        self.assertFalse(receipt.exists())

    def test_config_cannot_supply_a_saved_native_profile(self):
        with mock_native_run(native_result()):
            self.call()
        config = self.cwd / "peers.json"
        config.write_text(json.dumps({
            "agents": [duet.agent_state(agent) for agent in self.cfg.agents],
            "task": "test input",
        }), encoding="utf-8")
        parser = duet._build_arg_parser()
        args = parser.parse_args(["--config", str(config), "--dry-run"])
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr), self.assertRaises(SystemExit):
            duet._build_cfg_from_yaml(args, parser, {})
        self.assertIn("agy_profile is restored only from a prior Duet run", stderr.getvalue())

    def test_unknown_profile_rejects_success_result(self):
        _, payload, _ = native_result()
        result = 0, native_stream("unrestricted", payload), ""
        with mock_native_run(result):
            with self.assertRaisesRegex(duet.AgentRunError, "restricted agent profile"):
                self.call()
        self.assertIsNone(self.agent.session_id)

    def test_older_cli_does_not_receive_a_prompt(self):
        with mock_native_run(native_result(), version="1.3.3") as run:
            with self.assertRaisesRegex(duet.AgentRunError, "Antigravity CLI 1.3.4 or newer"):
                self.call()
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.args[0], ["agy", "--version"])

    def test_timeout_removes_peer_profile_without_recording_session(self):
        profiles = []

        def capture(command, **_kwargs):
            profiles.append(pathlib.Path(command[command.index("--add-dir") + 1]))

        timeout = subprocess.TimeoutExpired(["agy"], timeout=10)
        with mock_native_run(timeout, on_prompt=capture):
            with self.assertRaisesRegex(duet.AgentRunError, "timed out") as raised:
                self.call()
        self.assertEqual(raised.exception.finished_reason, duet.FINISHED_TIMEOUT)
        self.assertFalse(profiles[0].exists())
        self.assertIsNone(self.agent.session_id)

    def test_invalid_native_options_fail_config_validation_before_launch(self):
        for change, message in (
            ({"session_id": "latest"}, "conversation UUID"),
            ({"session_id": CONVERSATION}, "only a conversation Duet started"),
            ({"reasoning_effort": "minimal"}, "reasoning must be"),
            ({"extra_args": ["--settings", "{}"]}, "extra_args"),
        ):
            with self.subTest(change=change), mock.patch.object(duet, "_run") as run:
                self.cfg.agents[1] = duet.Agent(name="agy-config", backend="agy", **change)
                with self.assertRaisesRegex(SystemExit, message):
                    duet.validate_config(self.cfg)
                run.assert_not_called()

    def test_invalid_reasoning_is_rejected_with_metrics_enabled(self):
        self.cfg.metrics_enabled = True
        for value in ([], ["high"], {"level": "high"}, 1, "hgh"):
            with self.subTest(value=value), mock.patch.object(duet, "_run") as run:
                self.agent.reasoning_effort = value
                with self.assertRaisesRegex(SystemExit, "Antigravity reasoning must be"):
                    duet.validate_config(self.cfg)
                with self.assertRaisesRegex(duet.AgentRunError, "Antigravity reasoning must be"):
                    self.call()
                run.assert_not_called()

    def test_invalid_permission_mode_stops_before_config_or_direct_launch(self):
        for value in ("plna", None, ["plan"], {"mode": "plan"}):
            with self.subTest(value=value), mock.patch.object(duet, "_run") as run:
                self.cfg.permission_mode = value
                with self.assertRaisesRegex(SystemExit, "Antigravity permission_mode must be"):
                    duet.validate_config(self.cfg)
                with self.assertRaisesRegex(duet.AgentRunError, "Antigravity permission_mode must be"):
                    self.call()
                run.assert_not_called()

    def test_dry_run_hides_prompt_and_does_not_start_cli(self):
        self.cfg.dry_run = True
        with mock.patch.object(duet, "_run") as run:
            reply = self.call()
            run.assert_not_called()
        self.assertIn("[dry-run agy/agy-coder]", reply)
        self.assertNotIn("private peer message", reply)
        self.assertEqual(duet._agy_conversation_id(self.agent.session_id), self.agent.session_id)
        self.assertFalse(self.receipts.exists())
        self.cfg.dry_run = False
        with mock.patch.object(duet, "_run") as run:
            with self.assertRaisesRegex(duet.AgentRunError, "readable local Duet conversation receipt"):
                self.call(first_turn=False)
            run.assert_not_called()

    def test_native_metadata_preserves_session_counters_and_sanitizes_fields(self):
        self.cfg.metrics_enabled = True
        with mock_native_run(native_result(usage={"input_tokens": 50}), model="gemini-4-neon"):
            self.call()
        first_turn = dict(self.agent.last_call_metrics)
        usage = {"input_tokens": 129, "output_tokens": 10, "thinking_tokens": 2,
                 "cache_read_tokens": False, "unrecognized": 50}
        with mock_native_run(native_result(usage=usage), model="https://private.example/model"):
            self.call(first_turn=False)
        resumed = self.agent.last_call_metrics
        self.assertEqual(first_turn["model_reported"], "gemini-4-neon")
        self.assertNotIn("model_reported", resumed)
        self.assertEqual(first_turn["usage_scope"], "session")
        self.assertEqual(resumed["usage_scope"], "session")
        self.assertEqual(first_turn["usage"], {"input_tokens": 50})
        self.assertEqual(resumed["usage"], {"input_tokens": 129, "output_tokens": 10,
                                            "reasoning_tokens": 2})

    def test_parse_agy_tool_denials_counts_known_actions_and_sanitizes_unknowns(self):
        self.assertIsNone(duet.parse_agy_tool_denials({}))
        self.assertIsNone(duet.parse_agy_tool_denials({"denied_actions": None}))
        self.assertIsNone(duet.parse_agy_tool_denials("not-a-dict"))
        self.assertEqual(duet.parse_agy_tool_denials({"denied_actions": []}), {})
        entries = [
            {"action": "read_file", "display_name": "ReadFile"},
            {"action": "read_file", "display_name": "ReadFile"},
            {"action": "write_file", "display_name": "Edit"},
            {"action": "command", "display_name": "Bash"},
            {"action": "read_url", "display_name": "ReadUrl"},
            {"action": "execute_url", "display_name": "ExecUrl"},
            {"action": "mcp", "display_name": "Mcp"},
            {"action": "edit_file", "display_name": "EditFile"},
            {"action": "run_command", "display_name": "RunCommand"},
            {"action": "private-marker.txt", "display_name": "ReadFile"},
            {"action": "ToolExtra", "display_name": "ReadFile"},
            {"display_name": "ReadFile"},
            {"action": 7},
            "read_file",
            None,
        ]
        denials = duet.parse_agy_tool_denials({"denied_actions": entries})
        self.assertEqual(denials, {
            "read_file": 2, "write_file": 1, "command": 1, "read_url": 1,
            "execute_url": 1, "mcp": 1, "edit_file": 1, "run_command": 1,
            duet.TOOL_DENIAL_OTHER: 6,
        })
        self.assertNotIn("private-marker.txt", denials)
        self.assertNotIn("ReadFile", denials)
        self.assertEqual(
            duet.parse_agy_tool_denials({"denied_actions": [{"action": "read_file"}] * 10000}),
            {"read_file": 10000},
        )
        for bad in ("read_file", {}, True, 123):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(ValueError, "invalid denied_actions"):
                    duet.parse_agy_tool_denials({"denied_actions": bad})

    def test_denied_actions_empty_response_fails_with_actionable_error(self):
        cases = (
            (
                [{"action": "read_file", "display_name": "ReadFile"}],
                ("read_file×1", "--add-dir", "--task @FILE", ".env*", ".git/*"),
                ("Permit the required actions", "ReadFile"),
            ),
            (
                [{"action": "command", "display_name": "Bash"}],
                ("command×1", "Permit the required actions in Antigravity before launch."),
                ("--add-dir", "Bash"),
            ),
            (
                [{"action": "read_file", "display_name": "ReadFile"},
                 {"action": "command", "display_name": "Bash"}],
                ("command×1, read_file×1", "--add-dir", "--task @FILE",
                 "Permit the required actions in Antigravity before launch."),
                ("ReadFile", "Bash"),
            ),
            (
                [{"action": "private-marker.txt", "display_name": "ReadFile"}],
                ("other×1", "Permit the required actions in Antigravity before launch."),
                ("private-marker.txt", "ReadFile"),
            ),
        )
        for actions, expected, forbidden in cases:
            with self.subTest(actions=actions), mock_native_run(
                native_result(response="", denied_actions=actions)
            ):
                with self.assertRaises(duet.AgentRunError) as raised:
                    self.call()
                message = str(raised.exception)
                self.assertEqual(raised.exception.finished_reason, duet.FINISHED_AGENT_ERROR)
                for fragment in expected:
                    self.assertIn(fragment, message)
                for fragment in forbidden:
                    self.assertNotIn(fragment, message)
                self.assertIsNone(self.agent.session_id)
                self.assertIsNone(self.agent.last_tool_denials)
                self.assertFalse((self.receipts / f"{CONVERSATION}.json").exists())

    def test_denied_actions_invalid_type_and_resume_behavior(self):
        for bad in ("read_file", {}, True):
            with self.subTest(bad=bad), mock_native_run(native_result(denied_actions=bad)):
                with self.assertRaisesRegex(duet.AgentRunError, "invalid denied_actions") as raised:
                    self.call()
                self.assertEqual(raised.exception.finished_reason, duet.FINISHED_AGENT_ERROR)
                self.assertIsNone(self.agent.session_id)
                self.assertFalse((self.receipts / f"{CONVERSATION}.json").exists())

        with mock_native_run(native_result(denied_actions=[])):
            self.assertEqual(self.call(), "peer reply\n")
        self.assertEqual(self.agent.last_tool_denials, {})
        self.assertEqual(self.agent.session_id, CONVERSATION)

        with mock_native_run(native_result(
            conversation_id=OTHER_CONVERSATION,
            denied_actions=[{"action": "read_file", "display_name": "ReadFile"}],
        )):
            with self.assertRaisesRegex(duet.AgentRunError, "changed its pinned conversation_id"):
                self.call(first_turn=False)

        with mock_native_run(native_result(
            response="partial reply",
            denied_actions=[{"action": "read_file", "display_name": "ReadFile"}],
        )):
            with self.assertRaisesRegex(duet.AgentRunError, "permission denials \\(read_file×1\\)"):
                self.call(first_turn=False)
        self.assertEqual(self.agent.session_id, CONVERSATION)
        self.assertIsNone(self.agent.last_tool_denials)

    def test_run_duet_partial_approval_with_denied_actions_fails_closed_without_leaking_path(self):
        approval = (
            "Looks good.\n"
            "LGTM rationale: verified with synthetic test.\n"
            f"{duet.DEFAULT_SENTINEL}\n"
        )
        private_step = {
            "state": "ERROR",
            "tool_name": "read_file",
            "tool_info": {
                "parameters": {"Path": "/case/private-marker"},
                "error": {"message": 'permission check failed for read_file "/case/private-marker"'},
            },
        }
        cases = (
            [{"action": "read_file", "display_name": "ReadFile"},
             {"action": "private-marker.txt", "display_name": "ReadFile"}],
            [{"action": "read_file", "display_name": "ReadFile"}] * 10000,
        )
        for index, denied_actions in enumerate(cases):
            with self.subTest(index=index):
                self.agent = duet.Agent(name="agy-reviewer", backend="agy", role="reviewer")
                self.cfg = duet.DuetConfig(
                    cwd=self.cwd,
                    runs_dir=self.cwd / f"runs-denied-{index}",
                    task="Review the checkout",
                    agents=[self.other, self.agent],
                    permission_mode="plan",
                    max_turns=2,
                    metrics_enabled=False,
                )
                with mock_native_run(
                    native_result(response=approval, denied_actions=denied_actions),
                    step_updates=(private_step,),
                ), mock.patch.object(duet.signal, "signal"), \
                        mock.patch.object(duet.sys.stdin, "isatty", return_value=False), \
                        contextlib.redirect_stdout(io.StringIO()), \
                        contextlib.redirect_stderr(io.StringIO()):
                    state = duet.run_duet(self.cfg)
                run_dir = pathlib.Path(state["transcript_path"]).parent
                state_text = (run_dir / "state.json").read_text(encoding="utf-8")
                transcript_text = pathlib.Path(state["transcript_path"]).read_text(encoding="utf-8")
                status = duet.build_run_status(run_dir)
                self.assertEqual(state["finished_reason"], duet.FINISHED_AGENT_ERROR)
                self.assertEqual(len(state["history"]), 1)
                self.assertNotIn("approval_revision", state["history"][0])
                self.assertNotIn("tool_denials", state["history"][0])
                self.assertIsNone(status["tool_denials"])
                self.assertIsNone(self.agent.session_id)
                self.assertFalse((self.receipts / f"{CONVERSATION}.json").exists())
                self.assertIn("[duet] AGENT ERROR", transcript_text)
                self.assertIn("--add-dir", transcript_text)
                self.assertIn("--task @FILE", transcript_text)
                self.assertNotIn("private-marker", state_text)
                self.assertNotIn("private-marker", transcript_text)
                self.assertNotIn("private-marker", json.dumps(status))

    def test_run_duet_records_absent_vs_empty_denied_actions_cleanly(self):
        for label, overrides, expect_key, expect_status in (
            ("absent", {}, False, None),
            ("null", {"denied_actions": None}, False, None),
            ("empty", {"denied_actions": []}, True, 0),
        ):
            with self.subTest(label=label):
                receipt = self.receipts / f"{CONVERSATION}.json"
                if receipt.exists():
                    receipt.chmod(0o600)
                    receipt.unlink()
                self.agent = duet.Agent(name="agy-reviewer", backend="agy", role="reviewer")
                self.cfg = duet.DuetConfig(
                    cwd=self.cwd,
                    runs_dir=self.cwd / f"runs-clean-{label}",
                    task="Review the checkout",
                    agents=[self.other, self.agent],
                    permission_mode="plan",
                    max_turns=1,
                    metrics_enabled=False,
                )
                with mock_native_run(native_result(**overrides)), \
                        mock.patch.object(duet.signal, "signal"), \
                        mock.patch.object(duet.sys.stdin, "isatty", return_value=False), \
                        contextlib.redirect_stdout(io.StringIO()), \
                        contextlib.redirect_stderr(io.StringIO()):
                    state = duet.run_duet(self.cfg)
                run_dir = pathlib.Path(state["transcript_path"]).parent
                status = duet.build_run_status(run_dir)
                self.assertEqual(state["finished_reason"], duet.FINISHED_MAX_TURNS)
                if expect_key:
                    self.assertEqual(state["history"][0]["tool_denials"], {})
                else:
                    self.assertNotIn("tool_denials", state["history"][0])
                self.assertEqual(status["tool_denials"], expect_status)


if __name__ == "__main__":
    unittest.main()
