#!/usr/bin/env python3
"""Check the real Antigravity CLI's model-bound tool declarations with a local fixture."""

from __future__ import annotations

import json
import os
import pathlib
import shutil
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from urllib.parse import urlsplit

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))
import duet


MODEL = "gemini-4-neon-low"
FIXTURE_REPLY = "fixture done"
READ_TOOLS = {"read_file"}
EDIT_TOOLS = {"write_file", "edit_file", "run_command"}
INTERNAL_TOOLS = {"manage_task"}


class GeminiFixture(ThreadingHTTPServer):
    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), FixtureHandler)
        self.request_lock = threading.Lock()
        self.requests: list[tuple[list[str], set[str]]] = []

    def request_count(self) -> int:
        with self.request_lock:
            return len(self.requests)

    def declarations_for(self, marker: str, since: int) -> list[set[str]]:
        with self.request_lock:
            return [names for messages, names in self.requests[since:]
                    if any(marker in message for message in messages)]


class FixtureHandler(BaseHTTPRequestHandler):
    def log_message(self, _format: str, *_args: object) -> None:
        pass

    def send_payload(self, payload: dict, stream: bool = False) -> None:
        body = json.dumps(payload)
        data = (f"data: {body}\n\n" if stream else body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream" if stream else "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        self.send_payload({"models": [{
            "name": "models/gemini-4-neon",
            "supportedGenerationMethods": ["generateContent", "streamGenerateContent"],
        }]})

    def do_POST(self) -> None:
        method = urlsplit(self.path).path.rpartition(":")[2]
        if method not in {"generateContent", "streamGenerateContent"}:
            self.send_error(404)
            return
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        # On resume, Antigravity can append another user entry after the prompt.
        user_messages = [
            part["text"]
            for entry in payload.get("contents", []) if entry.get("role") == "user"
            for part in entry.get("parts", []) if isinstance(part.get("text"), str)
        ]
        if user_messages:
            names = {
                function["name"] for tool in payload.get("tools", [])
                for function in tool.get("functionDeclarations", tool.get("function_declarations", []))
            }
            with self.server.request_lock:
                self.server.requests.append((user_messages, names))
        self.send_payload({
            "candidates": [{
                "content": {"role": "model", "parts": [{"text": FIXTURE_REPLY}]},
                "finishReason": "STOP",
            }],
            "usageMetadata": {"promptTokenCount": 50, "candidatesTokenCount": 5, "totalTokenCount": 55},
        }, stream=method == "streamGenerateContent")


def check_scope(server: GeminiFixture, cwd: pathlib.Path, mode: str, expected: set[str]) -> None:
    if mode == "debate":
        config = duet._debate_config(["--cwd", str(cwd), "--agents", "claude,agy",
                                      "--partner-model", MODEL, "--task", "Check tool access.",
                                      "--timeout", "30", "--runs-dir", str(cwd / "runs")])
        agent = config.agents[1]
    else:
        agent = duet.Agent(name="agy-fixture", backend="agy", role="reviewer", model=MODEL)
        partner = duet.Agent(name="partner", backend="codex", role="reviewer")
        config = duet.DuetConfig(cwd=cwd, agents=[partner, agent], permission_mode=mode,
                                 per_turn_timeout=30, metrics_enabled=False)
    initial_id = None
    for phase in ("fresh", "resume"):
        marker = f"duet-native-tools-{mode}-{phase}"
        before = server.request_count()
        reply = duet.call_agent(agent, f"{marker}. Reply with fixture done.", config,
                                first_turn_for_agent=phase == "fresh")
        seen = server.declarations_for(marker, before)
        if reply.strip() != FIXTURE_REPLY or not seen:
            raise RuntimeError(f"{mode}/{phase}: no matching fixture request and reply")
        for declared in seen:
            missing = expected - declared
            unexpected = declared - expected - INTERNAL_TOOLS
            if missing or unexpected:
                raise RuntimeError(
                    f"{mode}/{phase}: missing tools {sorted(missing)}, unexpected tools {sorted(unexpected)}"
                )
        if not agent.session_id or (initial_id is not None and agent.session_id != initial_id):
            raise RuntimeError(f"{mode}/{phase}: conversation ID changed or is missing")
        initial_id = agent.session_id
        print(f"PASS: {mode}/{phase} model request uses the expected tools.")


def main() -> int:
    executable = shutil.which("agy")
    if executable is None:
        print("FAIL: native agy is required on PATH", file=sys.stderr)
        return 1
    binary = pathlib.Path(executable).absolute()
    with binary.open("rb") as stream:
        if stream.read(2) == b"#!":
            print("FAIL: put the native agy binary on PATH before any wrapper", file=sys.stderr)
            return 1

    with tempfile.TemporaryDirectory(prefix="duet-agy-tools-") as directory, GeminiFixture() as server:
        root = pathlib.Path(directory)
        home, cwd = root / "home", root / "project"
        settings = home / ".gemini" / "antigravity-cli" / "settings.json"
        cwd.mkdir()
        settings.parent.mkdir(parents=True)
        settings.write_text(json.dumps({"modelProvider": "gemini"}), encoding="utf-8")
        env = {
            "HOME": str(home),
            "TMPDIR": str(root),
            "PATH": os.pathsep.join((str(binary.parent), os.defpath)),
            "GEMINI_API_KEY": "fixture-only",
            "GOOGLE_GEMINI_BASE_URL": f"http://127.0.0.1:{server.server_port}",
        }
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            with patch.dict(os.environ, env, clear=True):
                check_scope(server, cwd, "plan", READ_TOOLS)
                check_scope(server, cwd, "acceptEdits", READ_TOOLS | EDIT_TOOLS)
                check_scope(server, cwd, "debate", set())
        except (duet.AgentRunError, RuntimeError) as error:
            print(f"FAIL: {error}", file=sys.stderr)
            return 1
        finally:
            server.shutdown()
            thread.join()
    return 0


if __name__ == "__main__":
    sys.exit(main())
