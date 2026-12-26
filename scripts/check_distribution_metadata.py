#!/usr/bin/env python3
"""Validate duet packaging and plugin metadata.

This is intentionally stdlib-only so CI can run the source metadata checks
before installing any build tools. Pass ``--artifacts dist`` after building to
also inspect the wheel and source distribution that would be uploaded.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import email.parser
import json
import os
import re
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path
from typing import Any

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - CI runs this on Python 3.11+.
    tomllib = None  # type: ignore[assignment]


ROOT = Path(__file__).resolve().parent.parent
PLUGIN_ROOT = ROOT / "plugins" / "duet"
CLAUDE_PLUGIN_ROOT = PLUGIN_ROOT
CLAUDE_PLUGIN_JSON = CLAUDE_PLUGIN_ROOT / ".claude-plugin" / "plugin.json"
CLAUDE_MARKETPLACE_JSON = ROOT / ".claude-plugin" / "marketplace.json"
CODEX_PLUGIN_ROOT = PLUGIN_ROOT
CODEX_PLUGIN_JSON = CODEX_PLUGIN_ROOT / ".codex-plugin" / "plugin.json"
CODEX_MARKETPLACE_JSON = ROOT / ".agents" / "plugins" / "marketplace.json"
SHARED_SKILL = PLUGIN_ROOT / "skills" / "duet" / "SKILL.md"
CODEX_PLUGIN_DOC = ROOT / "docs" / "CODEX_PLUGIN.md"
# OpenCode discovers the shared skill natively; this optional command forwards
# slash-command arguments to that skill without duplicating the recipe.
OPENCODE_COMMAND = PLUGIN_ROOT / "integrations" / "opencode" / "duet.md"
OPENCODE_PLUGIN_DOC = ROOT / "docs" / "OPENCODE_PLUGIN.md"
ZCODE_COMMAND = PLUGIN_ROOT / "integrations" / "zcode" / "duet.md"
ZCODE_DOC = ROOT / "docs" / "ZCODE.md"
PYPROJECT = ROOT / "pyproject.toml"
DUET_PY = ROOT / "duet.py"
# Store a digest so the blocked address cannot be read from the public source.
FORBIDDEN_EMAIL = (12, 23, "da7dbf1e82b716c75bc06a192f0fc69f9fca6d6b273681a5f53a96e638d3e0d6")
EXPECTED_EMAIL = "volkanaltan@gmail.com"
README_ABSOLUTE_LINKS = [
    "https://github.com/volkan/duet/blob/main/docs/INSTALLATION.md",
    "https://github.com/volkan/duet/blob/main/docs/USAGE.md",
    "https://github.com/volkan/duet/blob/main/docs/CODEX_PLUGIN.md",
    "https://github.com/volkan/duet/blob/main/.github/BRANCH_PROTECTION.md",
    "https://github.com/volkan/duet/blob/main/CLAUDE.md",
    "https://github.com/volkan/duet/blob/main/AGENTS.md",
]


def _fail(message: str) -> None:
    print(f"[check_distribution_metadata] {message}", file=sys.stderr)
    raise SystemExit(1)


def _load_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        _fail(f"{path.relative_to(ROOT)} is invalid JSON: {exc}")
    if not isinstance(data, dict):
        _fail(f"{path.relative_to(ROOT)} must contain a JSON object")
    return data


def _load_pyproject() -> dict[str, Any]:
    if tomllib is None:
        _fail("Python 3.11+ is required for tomllib-backed pyproject checks")
    return tomllib.loads(PYPROJECT.read_text(encoding="utf-8"))


def _require(mapping: dict[str, Any], key: str, label: str) -> Any:
    if key not in mapping:
        _fail(f"{label} is missing required key {key!r}")
    return mapping[key]


def _source_version(text: str, label: str) -> str:
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        _fail(f"{label} is not valid Python: {exc}")
    values = []
    for node in tree.body:
        if not isinstance(node, (ast.Assign, ast.AnnAssign)):
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [node.target]
        if not any(isinstance(target, ast.Name) and target.id == "__version__"
                   for target in targets):
            continue
        value_node = node.value
        if isinstance(value_node, ast.Constant) and isinstance(value_node.value, str):
            values.append(value_node.value)
    if len(values) != 1 or not re.fullmatch(r"\d+\.\d+\.\d+", values[0]):
        _fail(f"{label} must define one strict X.Y.Z __version__ string")
    return values[0]


def _runtime_version() -> str:
    return _source_version(DUET_PY.read_text(encoding="utf-8"), "duet.py")


def _tracked_files() -> list[Path]:
    result = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=ROOT,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    return [ROOT / os.fsdecode(path) for path in result.stdout.split(b"\0") if path]


def _contains_forbidden_email(text: str) -> bool:
    local_size, domain_size, digest = FORBIDDEN_EMAIL
    for at_sign in re.finditer("@", text):
        offset = at_sign.start()
        start = offset - local_size
        end = offset + 1 + domain_size
        if start >= 0 and end <= len(text):
            address = text[start:end].casefold().encode("utf-8", errors="surrogateescape")
            if hashlib.sha256(address).hexdigest() == digest:
                return True
    return False


def _assert_no_forbidden_text() -> None:
    matches = []
    for path in _tracked_files():
        text = path.read_text(encoding="utf-8", errors="ignore")
        if _contains_forbidden_email(text):
            name = path.relative_to(ROOT).as_posix()
            matches.append("[redacted path]" if _contains_forbidden_email(name) else name)
    if matches:
        _fail(f"forbidden employer email remains in tracked files: {', '.join(matches)}")


def _assert_project_metadata(pyproject: dict[str, Any], project: dict[str, Any]) -> None:
    if project.get("name") != "duet-cli":
        _fail("pyproject.toml project.name must remain 'duet-cli'")
    if project.get("dependencies") != []:
        _fail("pyproject.toml project.dependencies must stay empty")
    if "version" in project:
        _fail("pyproject.toml must derive version from duet.__version__, not duplicate it")
    if project.get("dynamic") != ["version"]:
        _fail("pyproject.toml project.dynamic must be exactly ['version']")
    scripts = project.get("scripts")
    if not isinstance(scripts, dict) or scripts.get("duet") != "duet:main":
        _fail("pyproject.toml must expose the console script duet = 'duet:main'")
    tool = pyproject.get("tool")
    setuptools = tool.get("setuptools") if isinstance(tool, dict) else None
    dynamic = setuptools.get("dynamic") if isinstance(setuptools, dict) else None
    version = dynamic.get("version") if isinstance(dynamic, dict) else None
    if not isinstance(version, dict) or version.get("attr") != "duet.__version__":
        _fail("pyproject.toml must derive package version from duet.__version__")


def _assert_conditional_worktree_defaults(text: str, label: str) -> None:
    """Keep custom agent launches from pre-adding exclusive CLI flags."""
    compact = re.sub(r"\s+", " ", text)
    for required in (
        "<conditional worktree defaults>",
        "never pass that placeholder literally",
        "`--worktree`",
        "`--no-worktree`",
        "`--worktree-path=PATH`",
        "`--require-worktree`",
        "`--allow-worktree-fallback`",
        "Do not pre-add `--recap`",
    ):
        if required not in compact:
            _fail(f"{label} is missing conditional-default guidance: {required!r}")

    shell_blocks = re.findall(r"```(?:bash|sh)\s*\n(.*?)```", text, re.DOTALL)
    custom_blocks = [block for block in shell_blocks if "--task-from-cmd" in block]
    if not custom_blocks:
        _fail(f"{label} must include a custom --task-from-cmd launch template")
    exclusive_defaults = (
        "--worktree",
        "--no-worktree",
        "--require-worktree",
        "--allow-worktree-fallback",
        "--recap",
        "--no-recap",
    )
    for block in custom_blocks:
        present = [flag for flag in exclusive_defaults if flag in block]
        if present:
            _fail(
                f"{label} custom launch must select exclusive defaults "
                f"conditionally outside the static command block: {', '.join(present)}"
            )


def _assert_claude_plugin_metadata(
    plugin: dict[str, Any],
    marketplace: dict[str, Any],
    version: str,
) -> None:
    if plugin.get("name") != "duet":
        _fail(".claude-plugin/plugin.json name must be 'duet'")
    if plugin.get("version") != version:
        _fail(".claude-plugin/plugin.json version must match duet.__version__")
    author = plugin.get("author")
    if not isinstance(author, dict) or author.get("name") != "Volkan Altan":
        _fail(".claude-plugin/plugin.json author.name must be 'Volkan Altan'")
    if author.get("email") != EXPECTED_EMAIL:
        _fail(f".claude-plugin/plugin.json author.email must be {EXPECTED_EMAIL!r}")

    owner = marketplace.get("owner")
    if not isinstance(owner, dict) or owner.get("name") != "Volkan Altan":
        _fail(".claude-plugin/marketplace.json owner.name must be 'Volkan Altan'")
    if owner.get("email") != EXPECTED_EMAIL:
        _fail(f".claude-plugin/marketplace.json owner.email must be {EXPECTED_EMAIL!r}")
    plugins = marketplace.get("plugins")
    if not isinstance(plugins, list) or not plugins:
        _fail(".claude-plugin/marketplace.json plugins must be a non-empty list")
    if not any(p.get("name") == "duet" and p.get("source") == "./plugins/duet"
               for p in plugins if isinstance(p, dict)):
        _fail(".claude-plugin/marketplace.json must list the duet plugin source './plugins/duet'")

    if plugin.get("skills") != "./skills/":
        _fail(".claude-plugin/plugin.json must expose the shared skills via './skills/'")
    if (ROOT / ".claude-plugin" / "plugin.json").exists():
        _fail("root .claude-plugin/plugin.json must be removed; the shared plugin lives under plugins/duet/")
    if (ROOT / "commands" / "duet.md").exists():
        _fail("root commands/duet.md must be removed; Claude uses the shared duet skill")


def _assert_codex_plugin_metadata(
    plugin: dict[str, Any],
    marketplace: dict[str, Any],
    version: str,
) -> None:
    if plugin.get("name") != "duet":
        _fail(".codex-plugin/plugin.json name must be 'duet'")
    if plugin.get("version") != version:
        _fail(".codex-plugin/plugin.json version must match duet.__version__")
    if plugin.get("skills") != "./skills/":
        _fail(".codex-plugin/plugin.json must expose skills via './skills/'")

    author = plugin.get("author")
    if not isinstance(author, dict) or author.get("name") != "Volkan Altan":
        _fail(".codex-plugin/plugin.json author.name must be 'Volkan Altan'")
    if author.get("email") != EXPECTED_EMAIL:
        _fail(f".codex-plugin/plugin.json author.email must be {EXPECTED_EMAIL!r}")

    interface = plugin.get("interface")
    if not isinstance(interface, dict):
        _fail(".codex-plugin/plugin.json interface must be an object")
    for key in (
        "displayName",
        "shortDescription",
        "longDescription",
        "developerName",
        "category",
    ):
        if not isinstance(interface.get(key), str) or not interface[key].strip():
            _fail(f".codex-plugin/plugin.json interface.{key} must be a non-empty string")
    default_prompt = interface.get("defaultPrompt")
    if not isinstance(default_prompt, list) or not default_prompt:
        _fail(".codex-plugin/plugin.json interface.defaultPrompt must be a non-empty list")
    capabilities = interface.get("capabilities")
    if not isinstance(capabilities, list) or not capabilities:
        _fail(".codex-plugin/plugin.json interface.capabilities must be a non-empty list")

    if marketplace.get("name") != "volkan-duet":
        _fail(".agents/plugins/marketplace.json name must be 'volkan-duet'")
    market_interface = marketplace.get("interface")
    if not isinstance(market_interface, dict) or not market_interface.get("displayName"):
        _fail(".agents/plugins/marketplace.json interface.displayName is required")
    plugins = marketplace.get("plugins")
    if not isinstance(plugins, list) or not plugins:
        _fail(".agents/plugins/marketplace.json plugins must be a non-empty list")
    duet_entries = [p for p in plugins if isinstance(p, dict) and p.get("name") == "duet"]
    if not duet_entries:
        _fail(".agents/plugins/marketplace.json must list the duet plugin")
    source = duet_entries[0].get("source")
    if (
        not isinstance(source, dict)
        or source.get("source") != "local"
        or source.get("path") != "./plugins/duet"
    ):
        _fail(".agents/plugins/marketplace.json duet source must be local './plugins/duet'")
    policy = duet_entries[0].get("policy")
    if not isinstance(policy, dict):
        _fail(".agents/plugins/marketplace.json duet policy must be an object")
    if policy.get("installation") != "AVAILABLE":
        _fail(".agents/plugins/marketplace.json duet policy.installation must be AVAILABLE")
    if policy.get("authentication") != "ON_INSTALL":
        _fail(".agents/plugins/marketplace.json duet policy.authentication must be ON_INSTALL")
    if duet_entries[0].get("category") != "Productivity":
        _fail(".agents/plugins/marketplace.json duet category must be Productivity")

    if not CODEX_PLUGIN_DOC.exists():
        _fail("docs/CODEX_PLUGIN.md must exist for the Codex plugin")


def _assert_local_skill_inputs(skill_text: str) -> None:
    if re.search(r"https?://", skill_text, re.IGNORECASE):
        _fail("Keep the shared Duet skill self-contained. Put web links in the host guides.")
    commands = re.sub(r"""\\\r?\n|['"]""", "", skill_text)
    if re.search(r"\bopencode\s+(?:models\b|api\s+model\.list\b)", commands):
        _fail("Let the OpenCode v2 peer validate effort without a separate model lookup.")


def _assert_shared_skill() -> None:
    if not SHARED_SKILL.exists():
        _fail("plugins/duet/skills/duet/SKILL.md must exist for all agent integrations")
    skill_text = SHARED_SKILL.read_text(encoding="utf-8")
    _assert_local_skill_inputs(skill_text)
    _assert_conditional_worktree_defaults(
        skill_text,
        "plugins/duet/skills/duet/SKILL.md",
    )
    for required in (
        "command -v duet",
        "command -v claude",
        "command -v codex",
        "duet --recipe review --run-info-file",
        "duet --status '<run_dir>' --json",
        "duet --stop '<run_dir>' --immediate",
        "schema_version == 1",
        "claude -p /review",
        "--partner codex:coder",
        "--lead-model",
        "--partner-model",
    ):
        if required not in skill_text:
            _fail(f"plugins/duet/skills/duet/SKILL.md is missing required text: {required!r}")


def _assert_opencode_command_metadata() -> None:
    if not OPENCODE_PLUGIN_DOC.exists():
        _fail("docs/OPENCODE_PLUGIN.md must exist for the OpenCode plugin")
    if not OPENCODE_COMMAND.exists():
        _fail("plugins/duet/integrations/opencode/duet.md must exist for the OpenCode command")
    command_text = OPENCODE_COMMAND.read_text(encoding="utf-8")
    for required in (
        "agent: build",
        "`duet` skill",
        "$ARGUMENTS",
    ):
        if required not in command_text:
            _fail(f"OpenCode command wrapper is missing required text: {required!r}")


def _assert_zcode_command_metadata() -> None:
    if not ZCODE_DOC.exists() or not ZCODE_COMMAND.exists():
        _fail("ZCode guide and optional command wrapper must exist")
    command_text = ZCODE_COMMAND.read_text(encoding="utf-8")
    for required in ("description:", "argument-hint:", "skills: [duet]", "`duet` skill"):
        if required not in command_text:
            _fail(f"ZCode command wrapper is missing required text: {required!r}")


def _assert_source_metadata() -> str:
    pyproject = _load_pyproject()
    claude_plugin = _load_json(CLAUDE_PLUGIN_JSON)
    claude_marketplace = _load_json(CLAUDE_MARKETPLACE_JSON)
    codex_plugin = _load_json(CODEX_PLUGIN_JSON)
    codex_marketplace = _load_json(CODEX_MARKETPLACE_JSON)
    version = _runtime_version()

    project = _require(pyproject, "project", "pyproject.toml")
    if not isinstance(project, dict):
        _fail("pyproject.toml [project] must be a table")
    _assert_project_metadata(pyproject, project)
    _assert_claude_plugin_metadata(claude_plugin, claude_marketplace, version)
    _assert_codex_plugin_metadata(codex_plugin, codex_marketplace, version)
    _assert_shared_skill()
    _assert_opencode_command_metadata()
    _assert_zcode_command_metadata()
    _assert_no_forbidden_text()
    return version


def _read_wheel_metadata(wheel_path: Path, version: str) -> str:
    metadata_name = f"duet_cli-{version}.dist-info/METADATA"
    with zipfile.ZipFile(wheel_path) as wheel:
        try:
            return wheel.read(metadata_name).decode("utf-8")
        except KeyError:
            _fail(f"{wheel_path.name} is missing {metadata_name}")


def _assert_wheel_runtime_version(wheel_path: Path, version: str) -> None:
    with zipfile.ZipFile(wheel_path) as wheel:
        try:
            source = wheel.read("duet.py").decode("utf-8")
        except KeyError:
            _fail(f"{wheel_path.name} is missing duet.py")
    wheel_version = _source_version(source, f"{wheel_path.name}:duet.py")
    if wheel_version != version:
        _fail(f"wheel duet.__version__ must be {version}, got {wheel_version}")


def _assert_wheel_metadata(metadata_text: str, version: str) -> None:
    parsed = email.parser.Parser().parsestr(metadata_text)
    if parsed.get("Name") != "duet-cli":
        _fail("wheel METADATA Name must be duet-cli")
    if parsed.get("Version") != version:
        _fail(f"wheel METADATA Version must be {version}")
    if parsed.get("Author") != "Volkan Altan":
        _fail("wheel METADATA Author must be Volkan Altan")
    if parsed.get("Requires-Python") != ">=3.9":
        _fail("wheel METADATA Requires-Python must be >=3.9")
    for link in README_ABSOLUTE_LINKS:
        if link not in metadata_text:
            _fail(f"wheel long-description is missing absolute README link {link}")
    relative_repo_links = re.findall(r"\]\(((?:docs/|\.github/|CLAUDE\.md|AGENTS\.md)[^)]+)\)",
                                     metadata_text)
    if relative_repo_links:
        _fail("wheel long-description contains relative repository links: "
              + ", ".join(sorted(set(relative_repo_links))))


def _assert_sdist_members(sdist_path: Path, version: str) -> None:
    prefix = f"duet_cli-{version}/"
    required = {
        f"{prefix}LICENSE",
        f"{prefix}README.md",
        f"{prefix}duet.py",
        f"{prefix}pyproject.toml",
        f"{prefix}tests/test_control_plane.py",
        f"{prefix}tests/test_duet.py",
        f"{prefix}scripts/bump_release_version.py",
        f"{prefix}scripts/duet_loop_e2e.py",
        f"{prefix}scripts/package_chatgpt_plugin.py",
        f"{prefix}scripts/check_sdist_tests.py",
        f"{prefix}scripts/check_distribution_metadata.py",
        f"{prefix}plugins/duet-chatgpt/plugin.json",
        f"{prefix}plugins/duet-chatgpt/LICENSE",
        f"{prefix}plugins/duet-chatgpt/skills/duet-chatgpt/SKILL.md",
        f"{prefix}plugins/duet-chatgpt/skills/duet-chatgpt/references/peer-brief.md",
        f"{prefix}packaging/duet-chatgpt/control.py",
        f"{prefix}packaging/duet-chatgpt/openai.json",
        f"{prefix}packaging/duet-chatgpt/mcp.json",
        f"{prefix}packaging/duet-chatgpt/summary.py",
        f"{prefix}packaging/duet-chatgpt/analysis.md",
        f"{prefix}packaging/duet-chatgpt/assets/icon.png",
    }
    with tarfile.open(sdist_path, "r:gz") as sdist:
        names = set(sdist.getnames())
    missing = sorted(required - names)
    if missing:
        _fail(f"{sdist_path.name} is missing expected member(s): {', '.join(missing)}")


def _assert_artifacts(dist_dir: Path, version: str) -> None:
    wheel_path = dist_dir / f"duet_cli-{version}-py3-none-any.whl"
    sdist_path = dist_dir / f"duet_cli-{version}.tar.gz"
    if not wheel_path.exists():
        _fail(f"missing wheel artifact {wheel_path}")
    if not sdist_path.exists():
        _fail(f"missing source artifact {sdist_path}")
    _assert_wheel_metadata(_read_wheel_metadata(wheel_path, version), version)
    _assert_wheel_runtime_version(wheel_path, version)
    _assert_sdist_members(sdist_path, version)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts", type=Path,
                        help="dist directory containing built sdist/wheel artifacts")
    args = parser.parse_args(argv)

    version = _assert_source_metadata()
    if args.artifacts:
        _assert_artifacts(args.artifacts, version)
    print(f"[check_distribution_metadata] ok: duet-cli {version}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
