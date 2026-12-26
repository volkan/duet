"""Offline launch coverage for Codex model families."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import duet


DUET = Path(__file__).resolve().parent.parent / "duet.py"
CATALOG_DIAGNOSTIC = "private catalog diagnostic fixture"
FAKE_PEER = """\
import json
import os
from pathlib import Path
import sys

peer = Path(sys.argv[0])
root = peer.parent.parent
args = sys.argv[1:]
with (root / "calls.jsonl").open("a", encoding="utf-8") as log:
    log.write(json.dumps([peer.name, *args]) + "\\n")
if peer.name == "claude":
    print(json.dumps({"result": "Fixture review.", "session_id": "review-id"}))
elif args[:2] == ["debug", "models"] or args[-2:] == ["debug", "models"]:
    catalog = Path.cwd() / "catalog.json"
    if "-c" in args:
        key, value = args[args.index("-c") + 1].split("=", 1)
        if key != "model_catalog_json":
            sys.exit(2)
        catalog = Path.cwd() / json.loads(value)
    print(catalog.read_text(encoding="utf-8"))
    print(os.environ["CATALOG_DIAGNOSTIC"], file=sys.stderr)
    sys.exit(int(os.environ.get("CATALOG_RC", "0")))
elif args[0] == "exec":
    session = (args[2] if args[1] == "resume" else
               "00000000-0000-0000-0000-" +
               str(len((root / "calls.jsonl").read_text().splitlines())).zfill(12))
    print(f"session id: {session}", file=sys.stderr)
    print("Fixture response.")
else:
    sys.exit(2)
"""


def catalog_model(slug: str, *efforts: str, visibility: str = "list") -> dict:
    return {
        "slug": slug,
        "visibility": visibility,
        "supported_reasoning_levels": [{"effort": effort} for effort in efforts],
    }


def option(args: list[str], name: str) -> str | None:
    return args[args.index(name) + 1] if name in args else None


class TestCodexFamilies(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        (self.bin / "sh").symlink_to("/bin/sh")
        for backend in ("codex", "claude"):
            shim = self.bin / backend
            shim.write_text(f"#!{sys.executable}\n{FAKE_PEER}", encoding="utf-8")
            shim.chmod(0o755)
        self.catalog = self.root / "catalog.json"
        self.log = self.root / "calls.jsonl"
        self.env = {
            "PATH": str(self.bin),
            "HOME": str(self.root),
            "DUET_METRICS": "0",
            "CATALOG_DIAGNOSTIC": CATALOG_DIAGNOSTIC,
        }

    def _set_catalog(self, *models: object, path: Path | None = None) -> None:
        (path or self.catalog).write_text(json.dumps({"models": models}), encoding="utf-8")

    def _config_with_partner_extra_args(self, *extra_args: str) -> Path:
        config = self.root / "duet.json"
        config.write_text(json.dumps({
            "cwd": str(self.root),
            "max_turns": 2,
            "agents": [
                {"name": "reviewer", "backend": "codex", "role": "reviewer", "model": "astra"},
                {"name": "coder", "backend": "codex", "role": "coder", "model": "astra",
                 "extra_args": extra_args},
            ],
        }), encoding="utf-8")
        return config

    def _run_duet(self, name: str, *args: str) -> subprocess.CompletedProcess:
        self.log.write_text("", encoding="utf-8")
        return subprocess.run(
            [sys.executable, str(DUET), "--runs-dir", str(self.root / f"{name}-runs"),
             "--run-info-file", str(self.root / f"{name}.json"), *args],
            cwd=self.root, env=self.env, stdin=subprocess.DEVNULL,
            text=True, capture_output=True, timeout=20,
        )

    def _run_dir(self, name: str) -> Path:
        info = json.loads((self.root / f"{name}.json").read_text(encoding="utf-8"))
        return Path(info["run_dir"])

    def _state(self, name: str) -> dict:
        return json.loads((self._run_dir(name) / "state.json").read_text(encoding="utf-8"))

    def _models_in_state(self, name: str) -> list:
        return [agent.get("model") for agent in self._state(name)["agents"]]

    def _calls(self) -> list[list[str]]:
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8").splitlines()]

    def test_config_pins_highest_compatible_slugs_across_turns_and_continue(self) -> None:
        self._set_catalog(
            catalog_model("gpt-6.2.10-astra", "xhigh"),
            catalog_model("gpt-6.2.9-astra", "xhigh"),
            catalog_model("gpt-6.3-astra", "high"),
            catalog_model("gpt-99-astra", "xhigh", visibility="hide"),
            catalog_model("gpt-99-astra-preview", "xhigh"),
            catalog_model("gpt-99..1-astra", "xhigh"),
            {"slug": "gpt-98-astra", "visibility": "list",
             "supported_reasoning_levels": ["xhigh"]},
            catalog_model("gpt-6.5-sol", "xhigh"),
            catalog_model("gpt-6.4-sol", "low"),
            catalog_model("gpt-6.3-sol", "low"),
            None,
        )
        cfg = self.root / "duet.json"
        cfg.write_text(json.dumps({
            "cwd": str(self.root),
            "task": "Review the fixture.",
            "max_turns": 4,
            "reasoning": "high",
            "codex_fast": True,
            "agents": [
                {"name": "reviewer", "backend": "codex", "role": "reviewer",
                 "model": "AsTrA", "reasoning_effort": "xhigh"},
                {"name": "coder", "backend": "codex", "role": "coder",
                 "model": "Sol", "reasoning_effort": "xhigh"},
            ],
        }), encoding="utf-8")

        result = self._run_duet("config", "--config", str(cfg))

        astra, sol = "gpt-6.2.10-astra", "gpt-6.4-sol"
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertIn(astra, output)
        self.assertIn(sol, output)
        self.assertEqual(self._models_in_state("config"), [astra, sol])
        catalog_call, *turns = self._calls()
        self.assertEqual(catalog_call, ["codex", "debug", "models"])
        self.assertTrue(all(call[:2] == ["codex", "exec"] for call in turns))
        self.assertEqual([option(call, "--model") for call in turns], [sol, astra, sol, astra])
        self.assertNotIn("resume", turns[0])
        self.assertNotIn("resume", turns[1])
        self.assertTrue(all(call[2] == "resume" for call in turns[2:]))
        for call, effort in zip(turns, ("low", "xhigh", "low", "xhigh")):
            self.assertIn(f"model_reasoning_effort={effort}", call)

        self._set_catalog(catalog_model("gpt-100-astra", "xhigh"),
                          catalog_model("gpt-100-sol", "low"))
        continued = self._run_duet(
            "continued", "--continue", str(self._run_dir("config")), "--turns", "2",
        )
        self.assertEqual(continued.returncode, 0, continued.stdout + continued.stderr)
        self.assertIn(astra, continued.stdout)
        self.assertIn(sol, continued.stdout)
        self.assertEqual(self._models_in_state("continued"), [astra, sol])
        self.assertEqual([call[:3] for call in self._calls()], [["codex", "exec", "resume"]] * 2)
        self.assertEqual([option(call, "--model") for call in self._calls()], [sol, astra])

    def test_cli_families_use_global_effort_when_requested(self) -> None:
        self._set_catalog(
            catalog_model("gpt-6-luna", "high"),
            {"slug": "gpt-7-luna", "visibility": "list"},
            {"slug": "gpt-99-luna", "supported_reasoning_levels": []},
            catalog_model("gpt-6.1-terra", "high"),
            catalog_model("gpt-6.10-terra"),
        )

        for name, reasoning, models in (
            ("default-effort", (), ["gpt-7-luna", "gpt-6.10-terra"]),
            ("high-effort", ("--reasoning", "high"), ["gpt-6-luna", "gpt-6.1-terra"]),
        ):
            with self.subTest(effort=name):
                result = self._run_duet(
                    name, "--task", "Review the fixture.", "--turns", "2",
                    "--lead", "codex:reviewer", "--lead-model", "LuNa", "--partner-model", "terra",
                    *reasoning,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(self._models_in_state(name), models)
                probe, *turns = self._calls()
                self.assertEqual(probe, ["codex", "debug", "models"])
                self.assertTrue(all(call[:2] == ["codex", "exec"] for call in turns))
                self.assertEqual([option(call, "--model") for call in turns], models[::-1])
                efforts = [arg for call in turns for arg in call
                           if arg.startswith("model_reasoning_effort=")]
                self.assertEqual(efforts, ["model_reasoning_effort=high"] * 2 if reasoning else [])

    def test_existing_worktree_peers_use_catalogs_for_their_own_cwds(self) -> None:
        worktree = self.root / "worktree"
        worktree.mkdir()
        self._set_catalog(catalog_model("gpt-7-astra"))
        self._set_catalog(catalog_model("gpt-8-astra"), path=worktree / "catalog.json")

        result = self._run_duet(
            "worktree", "--worktree-path", str(worktree), "--task", "Review the fixture.",
            "--turns", "2", "--lead", "codex:reviewer", "--lead-model", "astra",
            "--partner-model", "astra",
        )

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self._models_in_state("worktree"), ["gpt-7-astra", "gpt-8-astra"])
        calls = self._calls()
        self.assertEqual(calls.count(["codex", "debug", "models"]), 2)
        turns = [call for call in calls if call[:2] == ["codex", "exec"]]
        self.assertEqual([option(call, "--model") for call in turns],
                         ["gpt-8-astra", "gpt-7-astra"])

    def test_peer_catalog_override_changes_only_that_peers_family_selection(self) -> None:
        override = "alternate catalog.json"
        self._set_catalog(catalog_model("gpt-7-astra"))
        self._set_catalog(catalog_model("gpt-8-astra"), path=self.root / override)
        config = self._config_with_partner_extra_args("-c", f"model_catalog_json={json.dumps(override)}")

        result = self._run_duet("override", "--config", str(config), "--task", "Review the fixture.")

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self._models_in_state("override"), ["gpt-7-astra", "gpt-8-astra"])
        turns = [call for call in self._calls() if call[:2] == ["codex", "exec"]]
        self.assertEqual([option(call, "--model") for call in turns],
                         ["gpt-8-astra", "gpt-7-astra"])

    def test_family_with_native_effort_override_fails_before_kickoff(self) -> None:
        self._set_catalog(catalog_model("gpt-7-astra", "high"))
        config = self._config_with_partner_extra_args("-c", 'model_reasoning_effort="high"')

        result = self._run_duet(
            "effort-conflict", "--config", str(config),
            "--task-from-cmd", "printf 'ran' > kickoff-marker; printf 'seed'",
        )

        output = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, output)
        self.assertRegex(output, r"\breasoning_effort\b")
        self.assertEqual(self._state("effort-conflict")["finished_reason"], "setup_error")
        self.assertFalse((self.root / "kickoff-marker").exists())
        self.assertFalse(any(call[:2] == ["codex", "exec"] for call in self._calls()))

    def test_catalog_probe_does_not_mirror_or_log_stderr(self) -> None:
        config = duet.DuetConfig(
            cwd=self.root,
            agents=[duet.Agent("reviewer", "codex", model="astra"), duet.Agent("coder", "codex")],
        )
        catalog = json.dumps({"models": [catalog_model("gpt-7-astra")]})

        with mock.patch.object(duet, "_run", return_value=(0, catalog, CATALOG_DIAGNOSTIC)) as run:
            duet._resolve_codex_families(config)

        run.assert_called_once()
        self.assertFalse(run.call_args.kwargs["mirror_stderr"])
        self.assertIsNone(run.call_args.kwargs.get("stderr_log_path"))

    def test_non_family_codex_values_and_other_backends_pass_through(self) -> None:
        self._set_catalog(catalog_model("gpt-7-astra"))
        for index, value in enumerate(("gpt-6.2-astra", "astra-preview", None)):
            with self.subTest(model=value):
                name = f"pass-through-{index}"
                partner_args = ("--partner-model", value) if value is not None else ()
                result = self._run_duet(
                    name, "--task", "Review the fixture.", "--turns", "2",
                    "--lead-model", "astra", *partner_args,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertEqual(self._models_in_state(name), ["astra", value])
                codex, claude = self._calls()
                self.assertEqual(codex[:2], ["codex", "exec"])
                self.assertEqual(option(codex, "--model"), value)
                self.assertEqual(claude[0], "claude")
                self.assertEqual(option(claude, "--model"), "astra")

    def test_dry_run_never_queries_the_catalog_or_changes_family_values(self) -> None:
        result = self._run_duet(
            "preview", "--dry-run", "--task", "Review the fixture.",
            "--lead", "codex:reviewer", "--lead-model", "Astra", "--partner-model", "sol",
        )

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self._models_in_state("preview"), ["Astra", "sol"])
        self.assertEqual(self._calls(), [])

    def test_catalog_failure_prevents_kickoff_and_turns_without_raw_diagnostics(self) -> None:
        no_match = json.dumps({"models": [catalog_model("gpt-7-astra", "high")]})
        incompatible = json.dumps({"models": [
            catalog_model("gpt-7-astra", "low"), catalog_model("gpt-7-sol", "high"),
        ]})
        cases = (
            ("command-error", CATALOG_DIAGNOSTIC, 2),
            ("invalid-json", CATALOG_DIAGNOSTIC, 0),
            ("invalid-shape", json.dumps({"models": CATALOG_DIAGNOSTIC}), 0),
            ("no-match", no_match, 0),
            ("incompatible", incompatible, 0),
            ("missing-cli", "", 0),
        )
        for name, catalog, code in cases:
            with self.subTest(failure=name):
                self.catalog.write_text(catalog, encoding="utf-8")
                self.env["CATALOG_RC"] = str(code)
                missing_cli = name == "missing-cli"
                if missing_cli:
                    (self.bin / "codex").unlink()
                result = self._run_duet(
                    name, "--task-from-cmd", f"printf 'ran' > {name}-kickoff; printf 'seed'",
                    "--turns", "2", "--reasoning", "high",
                    "--lead", "codex:reviewer", "--lead-model", "astra", "--partner-model", "sol",
                )

                output = result.stdout + result.stderr
                self.assertNotEqual(result.returncode, 0, output)
                self.assertFalse((self.root / f"{name}-kickoff").exists())
                self.assertEqual(self._calls(), [] if missing_cli else [["codex", "debug", "models"]])
                state = self._state(name)
                self.assertEqual(state["finished_reason"], "setup_error")
                self.assertEqual([agent["model"] for agent in state["agents"]], ["astra", "sol"])
                self.assertNotIn(CATALOG_DIAGNOSTIC, output)
                for artifact in (self.root / f"{name}-runs").rglob("*"):
                    if artifact.is_file():
                        self.assertNotIn(CATALOG_DIAGNOSTIC, artifact.read_text(encoding="utf-8"))
