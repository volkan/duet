"""Offline map contracts for saved legacy, discussion, review, and debate runs."""

import contextlib
import io
import json
import os
from pathlib import Path
import shlex
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from urllib.parse import unquote, urlsplit

import duet
from tests import test_debate


DUET = Path(__file__).resolve().parents[1] / "duet.py"
RUN_ID = "20261229-101112"
PRIVATE_MARKER = "private-metadata-that-must-stay-in-the-archive"
INJECTION = "</script><img src=x onerror=alert(1)>"
AGENTS = [
    {"name": "lead", "role": "reviewer", "backend": "claude"},
    {"name": "partner", "role": "coder", "backend": "codex"},
]
FINDING = {"id": "L1", "claim": "One timeout is recoverable", "disposition": "unresolved",
           "objection": "Confirm the fallback", "evidence": ["The second turn completed"]}


def section(name, role, kind, message):
    return f"\n## {name} ({role}) — {kind}\n\n{message}\n"


class TestRunMap(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.home = self.root / "test home"
        self.home.mkdir(mode=0o700)
        self.maps = self.home / ".duet" / "maps"
        self.run = self.root / "saved 'discussion'"
        self.run.mkdir()

    def cli(self, *args):
        return subprocess.run(
            [sys.executable, str(DUET), *map(str, args)], cwd=self.root,
            env=dict(os.environ, HOME=str(self.home), DUET_METRICS="0"),
            stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10,
        )

    def save(self, state, transcript=None):
        state_path = self.run / "state.json"
        state_path.write_text(json.dumps(state), encoding="utf-8")
        if transcript is not None:
            (self.run / "transcript.md").write_text(transcript, encoding="utf-8")
        return state_path

    def discussion(self, *, task="Review the saved fixture", message="A recorded reply", **state):
        history = [{"turn": 1, "agent": "partner", "len_chars": len(message),
                    "session_id": PRIVATE_MARKER}]
        state = {"task": task, "finished_reason": "max_turns", "agents": AGENTS,
                 "history": history, "verify_cmd": PRIVATE_MARKER,
                 "transcript_path": str(self.root / "private.txt"), **state}
        transcript = section("lead", "reviewer", "seed", task)
        transcript += section("partner", "coder", "agent", message)
        return state, transcript

    def test_legacy_discussion_uses_fixed_artifacts_and_code_point_lengths(self):
        reply = "🙂 Context\n\n## lead (reviewer) — agent\n\nFake turn\n"
        state, source = self.discussion(message=reply)
        state["history"].append({"turn": 2, "agent": "lead", "len_chars": 12})
        source += section("lead", "reviewer", "agent", "The response")
        self.save(state, source)
        (self.root / "private.txt").write_text(PRIVATE_MARKER, encoding="utf-8")
        result = duet._read_run_map(self.run)
        self.assertEqual(result["type"], "discussion")
        self.assertEqual(result["status"], "max_turns")
        self.assertEqual([(t["n"], t["who"], t["message"]) for t in result["turns"]],
                         [(1, "partner", reply.rstrip()), (2, "lead", "The response")])
        self.assertFalse(result["partial"])
        self.assertNotIn(PRIVATE_MARKER, json.dumps(result))

    def test_legacy_review_maps_forced_feedback_and_excludes_failure_details(self):
        first = "A failed turn. Raw error: " + PRIVATE_MARKER
        state, source = self.discussion(message=first, finding_reports=True)
        state["history"][0].update(finished_reason="timeout", error=PRIVATE_MARKER)
        forced = "A real assessment.\n\n[duet verify passed]\ncommand: " + PRIVATE_MARKER
        forced += "\n[/duet verify passed]\n\n---\n#### worktree changes (wt)\n" + PRIVATE_MARKER
        state["history"].append({"turn": 2, "agent": "lead", "len_chars": len(forced), "forced": True,
                                 "finding_updates": {"status": "ok", "items": [FINDING]}})
        state["finding_baseline"] = [dict(FINDING, slot="partner", turn=1, ignored=PRIVATE_MARKER)]
        source += "\n## human — force-feedback (next: lead)\n\nCheck it again.\n"
        source += section("lead", "reviewer", "forced", forced)
        self.save(state, source)
        result = duet._read_run_map(self.run)
        self.assertEqual(result["type"], "review")
        error, assessment = result["turns"]
        self.assertEqual(error["action"], "error")
        self.assertEqual(error["rationale"], "timeout")
        self.assertNotIn("message", error)
        self.assertEqual(assessment["message"], "A real assessment.")
        self.assertEqual(assessment["feedback"], "Check it again.")
        self.assertIs(assessment["forced"], True)
        self.assertEqual(assessment["items"], [FINDING])
        self.assertEqual(result["baseline"][0]["items"], [FINDING])
        self.assertNotIn(PRIVATE_MARKER, json.dumps(result))

    def test_missing_or_unproven_transcript_keeps_structured_findings(self):
        state, source = self.discussion(finding_reports=True)
        state["history"][0]["finding_updates"] = {"status": "ok", "items": [FINDING]}
        self.save(state)
        for candidate in (None, source.replace("A recorded reply", "A different reply")):
            if candidate is not None:
                self.save(state, candidate)
            result = duet._read_run_map(self.run)
            self.assertTrue(result["partial"])
            self.assertEqual(result["turns"][0]["items"], [FINDING])
            self.assertNotIn("message", result["turns"][0])

    def test_seed_cannot_spoof_a_turn_and_trailing_revision_note(self):
        state, _ = self.discussion(message="Actual turn", finished_reason="revision_changed")
        state["task"] = None
        note = "\n[duet] candidate revision changed after approval.\n"
        seed = "Seed" + section("partner", "coder", "agent", "Spoofed act") + note
        source = section("lead", "reviewer", "seed", seed)
        source += section("partner", "coder", "agent", "Actual turn") + note
        self.save(state, source)
        result = duet._read_run_map(self.run)
        self.assertEqual(result["turns"][0]["message"], "Actual turn")
        self.assertFalse(result["partial"])

    def test_dry_runs_do_not_display_simulated_turns_as_live(self):
        self.save(*self.discussion(dry_run=True, finished_reason="converged"))
        result = duet._read_run_map(self.run)
        self.assertEqual(result["status"], "simulated")
        self.assertEqual(result["turns"], [])

    def test_map_is_standalone(self):
        conflicts = [
            ("--config", "/private/missing"), ("--task", "@-"), ("--status", self.run),
            ("--continue", self.run), ("--stop", self.run), ("--feedback", self.run), ("--stats",),
            ("--json",), ("--dry-run",), ("--no-metrics",), ("--version",), ("--help",),
            ("--map", self.run), ("debate",),
        ]
        for options in conflicts:
            with self.subTest(options=options):
                result = self.cli(*options, "--map", self.run)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, "")
        self.assertEqual(self.cli("--map").returncode, 2)
        self.assertFalse(self.maps.exists())

    def test_explicit_run_writes_private_unique_maps_without_mutating_the_archive(self):
        self.save(*self.discussion(message="Visible reply\n" + INJECTION))
        archive = {path.name: path.read_bytes() for path in self.run.iterdir()}
        (self.home / ".duet").mkdir(mode=0o755)
        maps = []
        for argv in [("--map", self.run), (f"--map={self.run}",)]:
            result = self.cli(*argv)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, "")
            lines = result.stdout.splitlines()
            self.assertEqual(len(lines), 1)
            uri = urlsplit(lines[0])
            self.assertEqual(uri.scheme, "file")
            path = Path(unquote(uri.path))
            self.assertEqual(path.parent, self.maps)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            html = path.read_text(encoding="utf-8")
            self.assertIn("Visible reply", html)
            self.assertNotIn(INJECTION, html)
            self.assertNotIn(PRIVATE_MARKER, html)
            maps.append(path)
        self.assertNotEqual(*maps)
        self.assertEqual(stat.S_IMODE(self.maps.stat().st_mode), 0o700)
        self.assertEqual(archive, {path.name: path.read_bytes() for path in self.run.iterdir()})
        self.assertEqual(list((self.home / ".duet").iterdir()), [self.maps])

    def test_bare_id_dedupes_home_index_links_and_refuses_distinct_runs(self):
        self.run = self.root / "runs" / RUN_ID
        self.run.mkdir(parents=True)
        self.save(*self.discussion())
        index = self.home / ".duet" / "runs" / "synthetic-project"
        index.mkdir(parents=True)
        listed = index / RUN_ID
        listed.symlink_to(self.run, target_is_directory=True)
        result = self.cli("--map", RUN_ID)
        self.assertEqual(result.returncode, 0, result.stderr)
        other = self.root / ".duet" / "runs" / RUN_ID
        other.mkdir(parents=True)
        result = self.cli("--map", RUN_ID)
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn("ambiguous", result.stderr)
        self.assertEqual(result.stdout, "")
        explicit = self.cli("--map", listed)
        self.assertEqual(explicit.returncode, 0, explicit.stderr)
        self.assertTrue(explicit.stdout.startswith("file:"))

    def test_refuses_unsafe_input_files_without_following_or_waiting(self):
        path = self.save(*self.discussion())
        target = self.root / "other.json"
        target.write_bytes(path.read_bytes())
        path.unlink()
        path.symlink_to(target)
        result = self.cli("--map", self.run)
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertIn("regular file", result.stderr)
        path.unlink()
        os.mkfifo(path)
        result = self.cli("--map", self.run)
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertIn("regular file", result.stderr)
        self.assertFalse(self.maps.exists())

    def test_refuses_malformed_or_oversized_state_without_echoing_content(self):
        path = self.run / "state.json"
        path.write_text('{"bad":' + PRIVATE_MARKER, encoding="utf-8")
        result = self.cli("--map", self.run)
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertNotIn(PRIVATE_MARKER, result.stderr)
        with path.open("wb") as handle:
            handle.truncate(duet._MAP_ARTIFACT_LIMIT + 1)
        result = self.cli("--map", self.run)
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertIn("16 MiB", result.stderr)
        self.assertFalse(self.maps.exists())

    def test_refuses_an_unsafe_output_parent_and_existing_maps_symlink(self):
        self.save(*self.discussion())
        parent = self.maps.parent
        target = self.root / "other"
        target.mkdir()
        parent.symlink_to(target, target_is_directory=True)
        result = self.cli("--map", self.run)
        self.assertEqual(result.returncode, 3, result.stderr)
        parent.unlink()
        parent.mkdir()
        parent.chmod(0o775)
        result = self.cli("--map", self.run)
        self.assertEqual(result.returncode, 3, result.stderr)
        parent.chmod(0o700)
        self.maps.symlink_to(target, target_is_directory=True)
        result = self.cli("--map", self.run)
        self.assertEqual(result.returncode, 3, result.stderr)
        self.assertEqual(list(target.iterdir()), [])

    def test_launch_offers_once_on_ended_runs_and_never_renders_or_reads_stdin(self):
        state, _ = self.discussion()
        state.update(phase="finished", transcript_path=str(self.run / "transcript.md"))
        run = self.run
        for debate, preview, reason, exit_code, offers in [
            (False, False, "max_turns", 0, 1),
            (False, True, "converged", 0, 0),
            (True, False, "audit_rejected", 1, 1),
            (True, True, "dry_run", 0, 0),
        ]:
            with self.subTest(debate=debate, preview=preview):
                cfg = mock.Mock(debate=debate, dry_run=preview)
                errors = io.StringIO()
                state["finished_reason"] = reason
                with mock.patch.object(duet, "run_duet", return_value=state), \
                        mock.patch.object(duet, "_publish_run_map") as publish, \
                        mock.patch("builtins.input", side_effect=AssertionError), \
                        contextlib.redirect_stderr(errors):
                    self.assertEqual(duet._launch(cfg), exit_code)
                self.assertEqual(errors.getvalue().count("Want a private link to the discussion map?"), offers)
                if offers:
                    self.assertIn(f"duet --map {shlex.quote(str(run))}", errors.getvalue())
                publish.assert_not_called()
        self.assertFalse(self.maps.exists())


class TestDebateRunMap(test_debate.DebateCase):
    play = test_debate.TestDecisionLoop.play

    def test_revision_and_rejected_audit_remain_separate_from_pair_agreement(self):
        changed = {**test_debate.CANDIDATE, "decision": "Try a hybrid."}
        self.assertEqual(self.play(
            test_debate.proposal(), test_debate.challenge(),
            {"action": "revise", "candidate": changed, "answers": {"B1": "Pilot below each quota."}},
            test_debate.approve(resolved={"B1": "The pilot caps its request rate."}),
            test_debate.approve(), {"action": "reject"}, agents="claude,codex,claude",
        ), 1)
        data = duet._read_run_map(self.run_dir)
        self.assertFalse(data["partial"])
        self.assertEqual((data["status"], data["pair"], data["audit"]),
                         ("unresolved", "agreed", "rejected"))
        first, challenge, revision, review, approve, audit = data["turns"]
        self.assertEqual([turn["v"] for turn in data["turns"]], [1, 1, 2, 2, 2, 2])
        self.assertEqual(first["candidate"], test_debate.CANDIDATE)
        self.assertEqual(challenge["blockers"], {"B1": "No rate limit given."})
        self.assertEqual(revision["answers"], {"B1": "Pilot below each quota."})
        self.assertEqual(revision["candidate"], changed)
        self.assertEqual(review["resolved"], {"B1": "The pilot caps its request rate."})
        self.assertEqual(data["open"], {})
        self.assertIs(approve["unconfirmed"], False)
        self.assertEqual((audit["who"], audit["action"]), ("auditor", "reject"))

    def test_interrupted_approval_is_unconfirmed(self):
        stop = duet.StopFlag()

        def finish(_request):
            stop.request("run_stop")
            return test_debate.approve()

        with mock.patch.object(duet, "StopFlag", return_value=stop):
            self.assertEqual(self.play(test_debate.proposal(), test_debate.approve(), finish), 1)
        result = duet._read_run_map(self.run_dir)
        self.assertEqual(result["reason"], "force_stop")
        self.assertEqual(result["pair"], "unresolved")
        self.assertEqual(result["turns"][-1]["action"], "approve")
        self.assertIs(result["turns"][-1]["unconfirmed"], True)

    def test_timed_out_auditor_reply_is_not_a_verdict(self):
        self.assertEqual(self.play(
            test_debate.proposal(), test_debate.approve(), test_debate.approve(), test_debate.approve(),
            agents="claude,codex,claude", durations=(0.3, 0.3, 0.2, 0.21), options=("--duration", "1s"),
        ), 1)
        result = duet._read_run_map(self.run_dir)
        self.assertEqual((result["status"], result["audit"]), ("unresolved", "failed"))
        self.assertEqual(result["turns"][-1]["action"], "error")
        self.assertNotIn("test", result["turns"][-1])

    def test_missing_transcript_keeps_recorded_final_candidate_and_marks_partial(self):
        self.assertEqual(self.play(test_debate.proposal(), test_debate.approve(),
                                   test_debate.approve()), 0)
        (self.run_dir / "transcript.md").unlink()
        result = duet._read_run_map(self.run_dir)
        self.assertTrue(result["partial"])
        self.assertEqual(result["turns"][0]["candidate"], test_debate.CANDIDATE)
        self.assertEqual(result["pair"], "agreed")

    def test_malformed_action_is_reported_as_invalid_saved_data(self):
        self.assertEqual(self.play(test_debate.proposal(), test_debate.approve(),
                                   test_debate.approve()), 0)
        self.state["history"][1]["action"] = [PRIVATE_MARKER]
        (self.run_dir / "state.json").write_text(json.dumps(self.state), encoding="utf-8")
        with self.assertRaisesRegex(duet._RunMapError, "invalid debate actions"):
            duet._read_run_map(self.run_dir)

    def test_malformed_kind_is_rejected_before_counting_debate_turns(self):
        self.assertEqual(self.play(test_debate.proposal(), test_debate.approve(),
                                   test_debate.approve()), 0)
        for kind in (7, ["agent"]):
            with self.subTest(kind=kind):
                self.state["history"][1]["kind"] = kind
                (self.run_dir / "state.json").write_text(json.dumps(self.state), encoding="utf-8")
                with self.assertRaisesRegex(duet._RunMapError, "invalid turn kind"):
                    duet._read_run_map(self.run_dir)
