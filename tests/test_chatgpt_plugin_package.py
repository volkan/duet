"""Verify private and public ChatGPT plugin exports and legacy summary support."""

import importlib.util
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
import zlib


ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("package_chatgpt_plugin", ROOT / "scripts/package_chatgpt_plugin.py")
package = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(package)


class TestChatGPTPluginPackage(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.plugin = self.root / "duet-chatgpt"
        shutil.copytree(package.PLUGIN, self.plugin)

    def test_export_is_self_contained_and_matches_source(self):
        manifest, files = package.validate(self.plugin)
        archive = package.build(self.root / "dist", self.plugin)
        self.assertEqual(archive.name, "duet-chatgpt-0.3.0.zip")
        self.assertEqual(manifest["name"], "duet-chatgpt")
        settings = manifest["extensions"]["com.openai"]
        self.assertEqual(set(settings), {"interface"})
        self.assertEqual(settings["interface"]["displayName"], "Duet")
        self.assertEqual(settings["interface"]["category"], "Productivity")
        self.assertEqual(settings["interface"]["capabilities"], [])
        self.assertEqual(len(settings["interface"]["defaultPrompt"]), 3)
        package.inspect_archive(archive, files)
        with zipfile.ZipFile(archive) as exported:
            self.assertCountEqual(exported.namelist(), [
                "plugin.json", "LICENSE", "skills/duet-chatgpt/SKILL.md",
                "skills/duet-chatgpt/references/peer-brief.md",
            ])
            skill = exported.read(package.SKILL + "SKILL.md").decode("utf-8")
        self.assertTrue(skill.split("\n---\n", 1)[1].lstrip("\n").startswith("# Duet\n"))
        for heading in ("## Debate", "## Brainstorm", "## Challenge", "## Decision"):
            self.assertIn(heading, skill.splitlines())
        self.assertIn("](references/peer-brief.md)", skill)
        self.assertEqual(archive.read_bytes(), package.build(self.root / "dist", self.plugin).read_bytes())

    def test_marketplace_source_excludes_legacy_controller(self):
        controller = self.plugin / package.SKILL / "scripts/control.py"
        self.assertFalse(controller.exists())
        controller.parent.mkdir(exist_ok=True)
        controller.write_bytes((package.PUBLIC / "control.py").read_bytes())
        with self.assertRaisesRegex(ValueError, "unexpected"):
            package.validate(self.plugin)

    def test_unexpected_files_are_rejected_before_export(self):
        (self.plugin / ".env").write_text("SECRET=must-not-be-packaged", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "unexpected"):
            package.build(self.root / "dist", self.plugin)
        self.assertFalse((self.root / "dist").exists())

    def test_symlinks_are_rejected(self):
        (self.plugin / "extra").symlink_to(self.plugin / "LICENSE")
        with self.assertRaisesRegex(ValueError, "symlink"):
            package.validate(self.plugin)

    def test_dangling_reference_is_rejected(self):
        skill = self.plugin / (package.SKILL + "SKILL.md")
        skill.write_text(skill.read_text() + "\n[Missing](references/missing.md)\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "missing skill reference"):
            package.validate(self.plugin)

    def test_archive_cannot_be_written_into_source(self):
        with self.assertRaisesRegex(ValueError, "outside"):
            package.build(self.plugin / "dist", self.plugin)

    def test_upload_prompt_rejects_overlong_or_multiline_values(self):
        manifest_path = self.plugin / "plugin.json"
        manifest = json.loads(manifest_path.read_text())
        for prompt in ("x" * 129, "First line\nSecond line", "First line\rSecond line"):
            with self.subTest(prompt=prompt):
                manifest["extensions"]["com.openai"]["interface"]["defaultPrompt"] = ["One", prompt, "Three"]
                manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "presentation"):
                    package.validate(self.plugin)

    def test_public_export_preserves_private_source_and_declares_publication(self):
        before = (self.plugin / "plugin.json").read_bytes()
        _, private_files = package.validate(self.plugin)
        archive = package.build(self.root / "public", self.plugin, public=True)
        self.assertEqual(archive.name, "duet-chatgpt-0.3.0-public.zip")
        manifest, files = package.package_contents(self.plugin, public=True)
        package.inspect_archive(archive, files)
        duplicate = package.build(self.root / "public-again", self.plugin, public=True)
        self.assertEqual(archive.read_bytes(), duplicate.read_bytes())
        self.assertEqual((self.plugin / "plugin.json").read_bytes(), before)
        self.assertEqual(manifest["name"], "duet-chatgpt")
        settings = manifest["extensions"]["com.openai"]
        self.assertEqual(settings["interface"]["displayName"], "Duet")
        self.assertEqual(settings["interface"]["category"], "Productivity")
        self.assertEqual(settings["interface"]["capabilities"], ["Interactive"])
        self.assertEqual(settings["publication"]["countries"], [])
        self.assertIs(settings["review"]["commerce"], False)
        self.assertEqual(settings["interface"]["logo"], "./assets/icon.png")
        self.assertEqual(len(settings["interface"]["defaultPrompt"]), 3)
        self.assertEqual(set(files) - set(private_files), {"assets/icon.png", "mcp.json"})
        self.assertEqual(set(private_files) - set(files), set())
        self.assertEqual(manifest["version"], "0.3.0")
        cases = settings["review"]["test_cases"]
        self.assertEqual(len(cases["positive"]), 5)
        self.assertEqual({item["tools_triggered"] for item in cases["positive"]},
                         {"check_discussion", "compare_scenarios"})
        self.assertEqual(len(cases["negative"]), 3)
        self.assertNotIn("apps", settings)
        connection = json.loads(files["mcp.json"])
        server = connection["mcpServers"]["duet-audit"]
        self.assertEqual(server["url"], "https://duet.volkanaltan.com/mcp")
        self.assertEqual(server["extensions"]["com.openai"]["auth"], {"type": "none"})
        skill_name = package.SKILL + "SKILL.md"
        private_skill = private_files[skill_name].decode("utf-8")
        self.assertEqual((self.plugin / skill_name).read_bytes(), private_files[skill_name])
        frontmatter, public_body = files[skill_name].decode("utf-8").split("\n---\n", 1)
        private_body = private_skill.split("\n---\n", 1)[1]
        self.assertIn("description: " + json.dumps(manifest["description"]), frontmatter.splitlines())
        self.assertTrue(public_body.startswith(private_body.rstrip() + "\n\n## Connected tools\n"))
        for tool in ("check_discussion", "compare_scenarios"):
            self.assertIn(tool, public_body)
            self.assertNotIn(tool, private_skill)
        for tool in ("audit_duet_run", "compare_duet_runs"):
            self.assertNotIn(tool, public_body + private_skill)
        server["headers"] = {"x-unexpected": "marker"}
        invalid = json.dumps(connection).encode()
        with self.assertRaisesRegex(ValueError, "MCP"):
            package.validate_public(manifest, {**files, "mcp.json": invalid})

    def test_summary_exports_only_selected_fields_and_run_local_ordinals(self):
        helper = package.PUBLIC / "summary.py"
        marker = "PRIVATE_MARKER"
        state = {
            "schema_version": 1, "kind": "duet.chatgpt.run", "task": marker,
            "finished_reason": "verification_failed", "turn_limit": 3,
            "history": [
                {"turn": i, "role": "coder" if i == 2 else "reviewer", "agent_id": marker,
                 "revision": label * 64, "outcome": "success", "approval_proposed": True,
                 "reply": marker} for i, label in enumerate("bcb", 1)
            ],
        }

        def export():
            (self.root / "state.json").write_text(json.dumps(state), encoding="utf-8")
            return subprocess.run([sys.executable, str(helper), "--run-dir", str(self.root)],
                                  text=True, capture_output=True)

        result = export()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(marker, result.stdout + result.stderr)
        data = json.loads(result.stdout)
        self.assertEqual([turn["revision"] for turn in data["history"]], [1, 2, 1])
        self.assertEqual(data["verification"], "failed")
        state["history"][1]["role"] = marker
        result = export()
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertNotIn(marker, result.stderr)

    def test_public_icon_and_bindings_are_checked(self):
        manifest, files = package.package_contents(self.plugin, public=True)
        icon = files["assets/icon.png"]
        for invalid in (b"not a png", icon[:16], icon[:24], icon[:-12], icon + b"trailing"):
            with self.subTest(icon=invalid[:10]):
                with self.assertRaisesRegex(ValueError, "PNG"):
                    package.validate_public(manifest, {**files, "assets/icon.png": invalid})
        manifest["extensions"]["com.openai"]["apps"] = "./.app.json"
        with self.assertRaisesRegex(ValueError, "bindings"):
            package.validate_public(manifest, files)
        manifest["extensions"]["com.openai"].pop("apps")
        manifest["extensions"]["com.openai"]["hooks"] = "./hooks/hooks.json"
        with self.assertRaisesRegex(ValueError, "hooks"):
            package.validate_public(manifest, files)

    def test_public_metadata_rejects_duplicate_or_too_many_prompts(self):
        for prompts in (["Same", " Same ", "Three"], ["One", "Two", "Three", "Four"],
                        ["One", None, "Three"], ["One", "Two"], "One"):
            with self.subTest(prompts=prompts):
                manifest = json.loads((self.plugin / "plugin.json").read_text())
                interface = manifest["extensions"]["com.openai"]["interface"]
                interface["defaultPrompt"] = prompts
                with self.assertRaisesRegex(ValueError, "presentation"):
                    package.validate_interface(interface)

    def test_private_export_rejects_stale_version_and_metadata(self):
        manifest_path = self.plugin / "plugin.json"
        current = manifest_path.read_text(encoding="utf-8")
        for key, value in (("version", "0.1.1"), ("version", None),
                           ("category", "Developer Tools"), ("capabilities", ["Interactive"])):
            with self.subTest(key=key, value=value):
                manifest = json.loads(current)
                target = manifest if key == "version" else manifest["extensions"]["com.openai"]["interface"]
                target[key] = value
                manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "version|presentation"):
                    package.validate(self.plugin)

    def test_public_export_rejects_malformed_or_stale_overlay(self):
        publication = self.root / "publication"
        shutil.copytree(package.PUBLIC, publication)
        manifest_path = publication / "openai.json"
        current = manifest_path.read_text(encoding="utf-8")
        for update, error in (({"version": "0.2.0"}, "versions must match"),
                              ({"interface": []}, "metadata sections"),
                              ({"description": None}, "metadata sections")):
            with self.subTest(update=update):
                manifest = json.loads(current)
                manifest.update(update)
                manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
                with self.assertRaisesRegex(ValueError, error):
                    package.package_contents(self.plugin, public=True, publication=publication)
        manifest = json.loads(current)
        manifest["interface"]["category"] = "Developer Tools"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "unexpected or missing public interface"):
            package.package_contents(self.plugin, public=True, publication=publication)

    def test_public_export_rejects_stale_connected_workflow(self):
        publication = self.root / "publication"
        shutil.copytree(package.PUBLIC, publication)
        analysis_path = publication / "analysis.md"
        current = analysis_path.read_text(encoding="utf-8")
        for analysis, error in ((current.replace("## Connected tools", "## Optional run analysis", 1),
                                 "connected tools section"),
                                (current + "\nCall audit_duet_run.\n", "unexpected tools")):
            with self.subTest(error=error):
                analysis_path.write_text(analysis, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, error):
                    package.package_contents(self.plugin, public=True, publication=publication)

    def test_public_review_cases_reject_legacy_tools_and_malformed_cases(self):
        manifest, files = package.package_contents(self.plugin, public=True)
        review = manifest["extensions"]["com.openai"]["review"]
        current = json.dumps(review["test_cases"])
        for kind, update, error in (
                ("positive", {"tools_triggered": "audit_duet_run"}, "both dialogue tools"),
                ("positive", {"tools_triggered": ["check_discussion"]}, "review cases: positive"),
                ("positive", {"expected_behavior": " "}, "review cases: positive"),
                ("negative", {"tools_triggered": "check_discussion"}, "review cases: negative")):
            with self.subTest(kind=kind, update=update):
                cases = json.loads(current)
                cases[kind][0].update(update)
                review["test_cases"] = cases
                with self.assertRaisesRegex(ValueError, error):
                    package.validate_public(manifest, files)

    def test_public_listing_requires_all_four_https_urls(self):
        manifest, files = package.package_contents(self.plugin, public=True)
        interface = manifest["extensions"]["com.openai"]["interface"]
        interface.pop("privacyPolicyURL")
        with self.assertRaisesRegex(ValueError, "privacyPolicyURL"):
            package.validate_public(manifest, files)

    def test_png_rejects_corrupt_chunks_and_invalid_image_layout(self):
        def chunk(kind, data):
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

        header = chunk(b"IHDR", struct.pack(">IIBBBBB", 256, 256, 8, 6, 0, 0, 0))
        ending = chunk(b"IEND", b"")
        prefix = b"\x89PNG\r\n\x1a\n" + header
        valid = prefix + chunk(b"IDAT", zlib.compress((b"\x00" + b"\x00" * 1024) * 256)) + ending
        package.validate_png(valid)
        # A valid ancillary chunk can exceed the portal byte limit even on a small canvas.
        padding = 1024 * 1024 - len(valid) - 12
        at_limit = prefix + chunk(b"duEt", bytes(padding)) + valid[len(prefix):]
        package.validate_png(at_limit)
        too_large = prefix + chunk(b"duEt", bytes(padding + 1)) + valid[len(prefix):]
        with self.assertRaisesRegex(ValueError, "1 MiB"):
            package.validate_png(too_large)
        width = 1025
        wide_header = chunk(b"IHDR", struct.pack(">IIBBBBB", width, width, 8, 0, 0, 0, 0))
        wide = prefix[:8] + wide_header + chunk(b"IDAT", zlib.compress(bytes((width + 1) * width))) + ending
        with self.assertRaisesRegex(ValueError, "dimensions"):
            package.validate_png(wide)
        corrupt = bytearray(valid)
        corrupt[45] ^= 1
        with self.assertRaisesRegex(ValueError, "checksum"):
            package.validate_png(bytes(corrupt))
        short_image = prefix + chunk(b"IDAT", zlib.compress(b"\x00")) + ending
        with self.assertRaisesRegex(ValueError, "pixel layout"):
            package.validate_png(short_image)
        bad_filter = prefix + chunk(b"IDAT", zlib.compress((b"\x05" + b"\x00" * 1024) * 256)) + ending
        with self.assertRaisesRegex(ValueError, "row filter"):
            package.validate_png(bad_filter)


if __name__ == "__main__":
    unittest.main()
