#!/usr/bin/env python3
"""Validate and export separate private and public ChatGPT plugin packages."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import sys
import tempfile
import zipfile
import zlib


ROOT = Path(__file__).resolve().parent.parent
PLUGIN = ROOT / "plugins" / "duet-chatgpt"
PUBLIC = ROOT / "packaging" / "duet-chatgpt"
SKILL = "skills/duet-chatgpt/"
FILES = {
    "plugin.json", "LICENSE", SKILL + "SKILL.md",
    SKILL + "references/peer-brief.md",
}
PUBLIC_FILES = {"assets/icon.png", "mcp.json"}
MODES = ("Debate", "Brainstorm", "Challenge", "Decision")
CONNECTED_HEADING = "## Connected tools"
DIALOGUE_TOOLS = {"check_discussion", "compare_scenarios"}
LEGACY_TOOLS = {"audit_duet_run", "compare_duet_runs"}
LISTING_URLS = ("websiteURL", "supportURL", "privacyPolicyURL", "termsOfServiceURL")
PUBLIC_INTERFACE_KEYS = {
    *LISTING_URLS, "longDescription", "logo", "composerIcon", "defaultPrompt", "capabilities",
}


def validate_interface(interface, public=False):
    if not isinstance(interface, dict):
        raise ValueError("plugin interface must be an object")
    for key in ("displayName", "shortDescription", "longDescription", "developerName"):
        if not isinstance(interface.get(key), str) or not interface[key].strip():
            raise ValueError("interface requires nonempty string: " + key)
    prompts = interface.get("defaultPrompt")
    if (not isinstance(prompts, list) or len(prompts) != 3
            or any(not isinstance(p, str) or not p.strip() or len(p) > 128
                   or "\n" in p or "\r" in p for p in prompts)):
        raise ValueError("invalid plugin presentation prompts")
    if len({" ".join(p.split()) for p in prompts}) != len(prompts):
        raise ValueError("duplicate plugin presentation prompts")
    if (len(interface["shortDescription"]) > 30
            or len(interface["displayName"]) > 30
            or len(interface["longDescription"]) > 4000
            or len(interface["developerName"]) > 80
            or interface["displayName"] != "Duet"
            or interface.get("category") != "Productivity"
            or interface.get("capabilities") != (["Interactive"] if public else [])):
        raise ValueError("invalid plugin presentation")


def validate_png(icon):
    if len(icon) > 1024 * 1024 or icon[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("public icon must be a PNG of at most 1 MiB")
    position = 8
    header = None
    compressed = bytearray()
    palette = False
    idat_closed = False
    ended = False
    while position + 12 <= len(icon):
        length = struct.unpack(">I", icon[position:position + 4])[0]
        kind = icon[position + 4:position + 8]
        end = position + 8 + length
        if end + 4 > len(icon):
            raise ValueError("truncated PNG chunk")
        payload = icon[position + 8:end]
        checksum = struct.unpack(">I", icon[end:end + 4])[0]
        if zlib.crc32(kind + payload) & 0xffffffff != checksum:
            raise ValueError("PNG chunk checksum mismatch")
        if header is None:
            if kind != b"IHDR" or length != 13:
                raise ValueError("PNG requires its complete IHDR first")
            header = struct.unpack(">IIBBBBB", payload)
        elif kind == b"IHDR":
            raise ValueError("duplicate PNG header")
        if kind == b"PLTE":
            if compressed or not length or length % 3 or length > 768:
                raise ValueError("invalid PNG palette")
            palette = True
        elif kind == b"IDAT":
            if idat_closed:
                raise ValueError("nonconsecutive PNG image data")
            compressed.extend(payload)
        elif compressed:
            idat_closed = True
        if kind == b"IEND":
            if length or end + 4 != len(icon):
                raise ValueError("invalid PNG ending")
            ended = True
            break
        if kind[0] & 32 == 0 and kind not in (b"IHDR", b"PLTE", b"IDAT", b"IEND"):
            raise ValueError("unsupported critical PNG chunk")
        position = end + 4
    if not ended or not header or not compressed:
        raise ValueError("incomplete PNG image")
    width, height, depth, color, compression, filtering, interlace = header
    depths = {0: (1, 2, 4, 8, 16), 2: (8, 16), 3: (1, 2, 4, 8), 4: (8, 16), 6: (8, 16)}
    if (not 256 <= width == height <= 1024 or depth not in depths.get(color, ())
            or compression or filtering or interlace not in (0, 1)
            or (color == 3 and not palette)):
        raise ValueError("invalid PNG dimensions or encoding")
    bits = depth * {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color]
    passes = ((0, 0, 1, 1),) if interlace == 0 else (
        (0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4),
        (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2),
    )
    rows = []
    for x, y, dx, dy in passes:
        columns, count = max(0, (width - x + dx - 1) // dx), max(0, (height - y + dy - 1) // dy)
        if columns and count:
            rows.extend([1 + (columns * bits + 7) // 8] * count)
    expected = sum(rows)
    inflater = zlib.decompressobj()
    try:
        # Bound inflation by the declared pixel layout instead of compressed size.
        pixels = inflater.decompress(compressed, expected + 1)
    except zlib.error as exc:
        raise ValueError("invalid PNG image data") from exc
    if len(pixels) != expected or not inflater.eof or inflater.unused_data or inflater.unconsumed_tail:
        raise ValueError("PNG image data does not match its pixel layout")
    offset = 0
    for size in rows:
        if pixels[offset] > 4:
            raise ValueError("invalid PNG row filter")
        offset += size


def validate_public(manifest, files):
    settings = manifest["extensions"]["com.openai"]
    if any(settings.get(key) is not None for key in ("apps", "hooks")):
        raise ValueError("public uploads cannot contain app bindings or lifecycle hooks")
    interface = settings["interface"]
    for key in LISTING_URLS:
        value = interface.get(key)
        if (not isinstance(value, str) or not value.startswith("https://")
                or len(value) > 1024):
            raise ValueError("public package requires a valid HTTPS listing URL: " + key)
    if any(interface.get(key) != "./assets/icon.png" for key in ("logo", "composerIcon")):
        raise ValueError("public icon references must point to the packaged icon")
    validate_png(files["assets/icon.png"])
    publication = settings.get("publication", {})
    if not isinstance(publication, dict):
        raise ValueError("public publication metadata must be an object")
    notes = publication.get("release_notes")
    if (publication.get("countries") != [] or not isinstance(notes, str) or not notes.strip()):
        raise ValueError("public package requires the confirmed targeting and release notes")
    review = settings.get("review", {})
    if not isinstance(review, dict) or review.get("commerce") is not False:
        raise ValueError("public package must preserve the confirmed no-commerce declaration")
    prompts = review.get("prompts")
    if (not isinstance(prompts, list) or not 1 <= len(prompts) <= 20
            or any(not isinstance(p, str) or not p.strip() or len(p) > 4000 for p in prompts)):
        raise ValueError("invalid public review prompts")
    expected = {
        "$schema": "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json",
        "mcpServers": {"duet-audit": {
            "type": "streamable-http", "url": "https://duet.volkanaltan.com/mcp",
            "extensions": {"com.openai": {"auth": {"type": "none"}}},
        }},
    }
    if json.loads(files["mcp.json"]) != expected:
        raise ValueError("unexpected public MCP connection")
    validate_review_cases(review.get("test_cases"))


def validate_review_cases(cases):
    if not isinstance(cases, dict) or set(cases) != {"positive", "negative"}:
        raise ValueError("public review requires positive and negative cases")
    base_fields = {"description", "prompt"}
    for kind, count, fields in (
            ("positive", 5, base_fields | {"tools_triggered", "expected_behavior"}),
            ("negative", 3, base_fields)):
        items = cases[kind]
        if (not isinstance(items, list) or len(items) != count
                or any(not isinstance(item, dict) or set(item) != fields or any(
                    not isinstance(value, str) or not value.strip() for value in item.values()
                ) for item in items)):
            raise ValueError("invalid public review cases: " + kind)
    if {item["tools_triggered"] for item in cases["positive"]} != DIALOGUE_TOOLS:
        raise ValueError("positive public review cases must cover both dialogue tools only")


def validate_manifest(manifest, public):
    if not isinstance(manifest, dict):
        raise ValueError("plugin manifest must be an object")
    version = manifest.get("version")
    if (manifest.get("$schema") != "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
            or manifest.get("name") != "duet-chatgpt"
            or not isinstance(version, str) or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version)
            or tuple(map(int, version.split("."))) < (0, 3, 0)):
        raise ValueError("invalid portable plugin identity, schema, or version")
    if any(key in manifest for key in ("skills", "mcpServers", "apps", "interface")):
        raise ValueError("portable components must use their standard locations")
    extensions = manifest.get("extensions")
    if not isinstance(extensions, dict) or set(extensions) != {"com.openai"}:
        raise ValueError("invalid portable plugin extensions")
    settings = extensions["com.openai"]
    fields = {"interface", "review", "publication"} if public else {"interface"}
    if not isinstance(settings, dict) or set(settings) != fields:
        raise ValueError("invalid portable plugin settings or bindings")
    validate_interface(settings["interface"], public=public)


def validate_skill(files, public):
    content = files[SKILL + "SKILL.md"]
    skill = content.decode("utf-8")
    if len(content) > 1024 * 1024 or not skill.startswith("---\n"):
        raise ValueError("invalid skill frontmatter or size")
    # These two YAML scalars use JSON quoting, so no YAML dependency is needed.
    frontmatter, body = skill[4:].split("\n---\n", 1)
    metadata = dict(line.split(": ", 1) for line in frontmatter.splitlines())
    metadata = {key: json.loads(value) for key, value in metadata.items()}
    if (len(frontmatter.splitlines()) != 2 or set(metadata) != {"name", "description"}
            or metadata.get("name") != "duet-chatgpt"
            or not isinstance(metadata.get("description"), str)
            or not metadata["description"].strip() or not body.lstrip("\n").startswith("# Duet\n")):
        raise ValueError("invalid skill name, description, or workflow")
    headings = body.splitlines()
    if any(headings.count("## " + mode) != 1 for mode in MODES):
        raise ValueError("skill requires Debate, Brainstorm, Challenge, and Decision modes")
    if headings.count(CONNECTED_HEADING) != int(public):
        raise ValueError("skill connected tools section must be public only")
    if any(tool in skill for tool in LEGACY_TOOLS) or (
            not public and any(tool in skill for tool in DIALOGUE_TOOLS)):
        raise ValueError("unexpected tools in skill workflow")
    for target in re.findall(r"\]\(([^)]+)\)", body):
        if target.startswith(("/", "http:", "https:")) or ".." in Path(target).parts:
            raise ValueError("skill references must stay inside the package")
        if SKILL + target not in files:
            raise ValueError("missing skill reference: " + target)


def validate(root=PLUGIN, public=False):
    paths = list(root.rglob("*"))
    if root.is_symlink() or any(path.is_symlink() for path in paths):
        raise ValueError("plugin must not contain symlinks")
    if any(not (path.is_dir() or path.is_file()) for path in paths):
        raise ValueError("plugin must contain only regular files and directories")
    names = {path.relative_to(root).as_posix() for path in paths if path.is_file()}
    expected = FILES | (PUBLIC_FILES if public else set())
    if names != expected:
        raise ValueError("unexpected or missing package files: " + str(sorted(names ^ expected)))
    files = {name: (root / name).read_bytes() for name in sorted(names)}
    manifest = json.loads(files["plugin.json"])
    validate_manifest(manifest, public)
    if public:
        validate_public(manifest, files)
    if files["LICENSE"] != (ROOT / "LICENSE").read_bytes():
        raise ValueError("plugin must preserve the repository license")
    validate_skill(files, public)
    return manifest, files


def inspect_archive(path, files):
    with zipfile.ZipFile(path) as archive:
        if len(archive.namelist()) != len(files) or set(archive.namelist()) != set(files):
            raise ValueError("archive members do not match the plugin")
        for name, content in files.items():
            if archive.read(name) != content:
                raise ValueError("archive content mismatch: " + name)


def public_asset(publication, name):
    source = publication / name
    if source.is_symlink() or source.parent.is_symlink() or publication.is_symlink():
        raise ValueError("public asset must not be a symlink")
    if not source.is_file():
        raise ValueError("public asset must be a regular file: " + name)
    return source.read_bytes()


def public_skill(skill, description, analysis):
    frontmatter, body = skill.decode("utf-8").split("\n---\n", 1)
    frontmatter = re.sub(r"(?m)^description: .+$", lambda _: "description: " + json.dumps(description), frontmatter)
    analysis = analysis.decode("utf-8").strip()
    if (not analysis.startswith(CONNECTED_HEADING + "\n")
            or any(tool not in analysis for tool in DIALOGUE_TOOLS)):
        raise ValueError("public skill requires a connected tools section for both dialogue tools")
    return (frontmatter + "\n---\n" + body.rstrip() + "\n\n" + analysis + "\n").encode("utf-8")


def package_contents(root=PLUGIN, public=False, publication=PUBLIC):
    manifest, files = validate(root)
    if not public:
        return manifest, files
    metadata = json.loads(public_asset(publication, "openai.json"))
    if (not isinstance(metadata, dict)
            or set(metadata) != {"version", "description", "interface", "review", "publication"}
            or any(not isinstance(metadata[key], str) or not metadata[key].strip() for key in ("version", "description"))
            or any(not isinstance(metadata[key], dict) for key in ("interface", "review", "publication"))):
        raise ValueError("invalid public metadata sections")
    if metadata["version"] != manifest["version"]:
        raise ValueError("public and private plugin versions must match")
    if set(metadata["interface"]) != PUBLIC_INTERFACE_KEYS:
        raise ValueError("unexpected or missing public interface metadata")
    manifest["description"] = metadata["description"]
    settings = manifest["extensions"]["com.openai"]
    settings["interface"].update(metadata["interface"])
    settings.update({key: metadata[key] for key in ("review", "publication")})
    files["plugin.json"] = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    files["assets/icon.png"] = public_asset(publication, "assets/icon.png")
    files["mcp.json"] = public_asset(publication, "mcp.json")
    files[SKILL + "SKILL.md"] = public_skill(
        files[SKILL + "SKILL.md"], manifest["description"], public_asset(publication, "analysis.md"),
    )
    with tempfile.TemporaryDirectory(prefix="duet-public-package-") as temporary:
        staging = Path(temporary) / manifest["name"]
        for name, content in files.items():
            target = staging / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        return validate(staging, public=True)


def build(output_dir, root=PLUGIN, public=False, publication=PUBLIC):
    manifest, files = package_contents(root, public, publication)
    output_dir = output_dir.resolve()
    if output_dir == root.resolve() or root.resolve() in output_dir.parents:
        raise ValueError("write archives outside the plugin source directory")
    output_dir.mkdir(parents=True, exist_ok=True)
    suffix = "-public" if public else ""
    destination = output_dir / ("duet-chatgpt-" + manifest["version"] + suffix + ".zip")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=output_dir, delete=False) as stream:
            temporary = Path(stream.name)
        with zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, content in files.items():
                info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                info.external_attr = 0o100644 << 16
                archive.writestr(info, content)
        inspect_archive(temporary, files)
        if package_contents(root, public, publication)[1] != files:
            raise ValueError("source changed during packaging; rebuild")
        os.replace(str(temporary), str(destination))
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()
    return destination


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, help="build an inspected ZIP in this directory")
    parser.add_argument("--public", action="store_true", help="apply confirmed public listing metadata and icon")
    args = parser.parse_args(argv)
    try:
        manifest, _ = package_contents(public=args.public)
        if args.output_dir:
            path = build(args.output_dir, public=args.public)
            print(str(path))
            print("SHA-256: " + hashlib.sha256(path.read_bytes()).hexdigest())
        else:
            print("[chatgpt-plugin] ok: duet-chatgpt " + manifest["version"])
        return 0
    except (OSError, ValueError, KeyError, TypeError, SyntaxError) as exc:
        print("[chatgpt-plugin] " + str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
