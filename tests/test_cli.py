import json
import os
import pty
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from agents_bar import clients, session
from agents_bar.store import BarError, Store


FAKE_CLIENT = """#!/usr/bin/env python3
import json
import os
import sys
import time
from pathlib import Path

agent = Path(sys.argv[0]).name
if agent in {"grok", "gemini"}:
    prompt = sys.argv[sys.argv.index("-p") + 1]
    assert sys.argv[sys.argv.index("--output-format") + 1] == "json"
elif agent == "opencode":
    prompt = sys.argv[-1]
else:
    prompt = sys.stdin.read()
discussion = json.loads(prompt.split("as discussion data.\\n\\n", 1)[1])
messages = discussion["messages"]
if "turn is a proposal" in prompt:
    if any(message["kind"] == "proposal" for message in messages):
        sys.exit(2)
    reply = f"Independent proposal from {agent}."
elif "turn is a reply" in prompt:
    pause = os.environ.get("TEST_PAUSE_MARKER")
    if pause and not Path(pause).exists():
        Path(pause).touch()
        time.sleep(20)
    proposals = [message for message in messages if message["kind"] == "proposal"]
    assert len(proposals) == int(os.environ.get("TEST_PROPOSAL_COUNT", "3"))
    latest_note = [message for message in messages if message["author"] == "you"][-1]
    reply = 'Revise #' + str(proposals[0]['id']) + ' for ' + latest_note['text']
else:
    reply = "Recommendation based on #1."
if agent == "codex":
    Path(sys.argv[sys.argv.index("--output-last-message") + 1]).write_text(reply)
elif agent == "claude":
    print(json.dumps({"result": reply, "is_error": False}))
elif agent == "grok":
    assert os.environ["XAI_API_KEY"] == "test-key"
    assert Path(os.environ["GROK_HOME"]).parent.resolve() == Path.cwd()
    assert sys.argv[sys.argv.index("--disallowed-tools") + 1] == "read_file"
    print(json.dumps({"text": reply}))
elif agent == "gemini":
    assert os.environ["GEMINI_API_KEY"] == "test-key"
    config = Path(os.environ["GEMINI_CLI_HOME"]) / ".gemini"
    policy = (config / "policies/discussion.toml").read_text()
    assert 'decision = "deny"' in policy
    print(json.dumps({"response": reply}))
else:
    print(json.dumps({"type": "text", "part": {"text": reply}}))
"""

ROOT = Path(__file__).resolve().parents[1]


class TableTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.work = Path(temporary.name)
        self.base = [sys.executable, "-m", "agents_bar", "--db", str(self.work / "bar.db")]
        self.env = {**os.environ, "PATH": os.path.relpath(self.work, ROOT),
                    "XAI_API_KEY": "test-key", "GEMINI_API_KEY": "test-key"}
        for variable in ("URL", "MODEL", "API_KEY"):
            self.env.pop(f"AGENTS_BAR_LLAMA_CPP_{variable}", None)
        for agent in clients.COMMAND_AGENTS:
            client = self.work / agent
            client.write_text(FAKE_CLIENT.replace("/usr/bin/env python3", sys.executable, 1),
                              encoding="utf-8")
            client.chmod(0o700)

    def command(self, *args, check=True, input_text=""):
        return subprocess.run(
            self.base + list(args), cwd=ROOT, env=self.env, capture_output=True,
            input=input_text, text=True, timeout=10, check=check,
        )

    def transcript(self, table):
        return [json.loads(line) for line in self.command("read", table, "--json").stdout.splitlines()]

    def test_codex_turns_skip_user_config_and_rules(self):
        command, _ = clients._launch("codex", "prompt", Path("/tmp"))
        self.assertIn("--ignore-user-config", command)
        self.assertIn("--ignore-rules", command)

    def test_detects_and_runs_clients_outside_path(self):
        grok_bin = self.work / "grok-install/bin"
        grok_bin.mkdir(parents=True)
        (self.work / "grok").rename(grok_bin / "grok")
        self.env["GROK_HOME"] = str(grok_bin.parent)
        gemini_bin = self.work / "npm-install/bin"
        gemini_bin.mkdir(parents=True)
        (self.work / "gemini").rename(gemini_bin / "gemini")
        self.env["NPM_CONFIG_PREFIX"] = str(gemini_bin.parent)

        self.assertEqual(list(clients.COMMAND_AGENTS), self.command("agents").stdout.splitlines())
        self.assertFalse((self.work / "bar.db").exists())
        table = self.command("open", "Use the available clients").stdout.strip()
        self.command("run", table, "--detect", "--rounds", "0")

        _, *messages = self.transcript(table)
        self.assertEqual([(agent, "proposal") for agent in clients.COMMAND_AGENTS],
                         [(row["author"], row["kind"]) for row in messages])

    def test_interactive_selection_is_saved_in_turn_order(self):
        table = self.command("open", "Choose who joins").stdout.strip()
        picked = self.command("run", table, "--select-agents", "--until", "proposals",
                              input_text="unknown\n4 grok\n4 gemini\n")
        self.assertIn("4. grok", picked.stderr)
        self.assertIn("5. gemini", picked.stderr)
        self.assertIn("Choose each listed client at most once.", picked.stderr)
        self.command("post", table, "Focus on the selected clients.")
        self.env["TEST_PROPOSAL_COUNT"] = "2"
        resumed = self.command("run", table, "--select-agents")
        self.assertEqual("", resumed.stderr)
        self.command("last-orders", table)
        _, *messages = self.transcript(table)
        self.assertEqual(
            [("grok", "proposal"), ("gemini", "proposal"), ("you", "note"),
             ("grok", "reply"), ("gemini", "reply"), ("grok", "summary")],
            [(row["author"], row["kind"]) for row in messages],
        )

    def test_failed_detection_or_selection_leaves_roster_unset(self):
        table = self.command("open", "Retry after finding clients").stdout.strip()
        store = Store(self.work / "bar.db")
        with patch("agents_bar.session.installed_agents", return_value={}):
            with self.assertRaisesRegex(BarError, "No supported clients found"):
                session.run(store, int(table), None, 0, 120, False, detect=True)
        cancelled = self.command("run", table, "--select-agents", check=False)
        self.assertEqual(1, cancelled.returncode)
        self.assertIn("No selection received", cancelled.stderr)
        self.command("run", table, "--select-agents", "--rounds", "0", input_text="\n")
        _, *messages = self.transcript(table)
        self.assertEqual(list(clients.COMMAND_AGENTS), [row["author"] for row in messages])

    def test_first_terminal_run_prompts_for_roster(self):
        table = self.command("open", "Choose from a terminal").stdout.strip()
        primary, terminal = pty.openpty()
        try:
            os.write(primary, b"4\n")
            result = subprocess.run(
                self.base + ["run", table, "--rounds", "0"], cwd=ROOT, env=self.env,
                stdin=terminal, capture_output=True, text=True, timeout=10, check=True,
            )
        finally:
            os.close(terminal)
            os.close(primary)
        self.assertIn("4. grok", result.stderr)
        _, *messages = self.transcript(table)
        self.assertEqual([("grok", "proposal")],
                         [(row["author"], row["kind"]) for row in messages])

    def test_resume_and_close(self):
        table = self.command("open", "How do we coordinate?").stdout.strip()
        self.command("run", table, "--until", "proposals")
        self.assertEqual(["proposal"] * 3, [row["kind"] for row in self.transcript(table)[1:]])
        self.command("post", table, "--reply-to", "1", "--", "Keep it local.")

        marker = self.work / "pause-marker"
        self.env["TEST_PAUSE_MARKER"] = str(marker)
        with subprocess.Popen(
            self.base + ["run", table], cwd=ROOT, env=self.env,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        ) as process:
            try:
                deadline = time.monotonic() + 5
                while not marker.exists() and process.poll() is None and time.monotonic() < deadline:
                    time.sleep(0.03)
                self.assertTrue(marker.exists())
                competing = self.command("run", table, check=False)
                self.assertIn("active coordinator", competing.stderr)
                self.command("stop", table)
                process.communicate(timeout=5)
                self.assertEqual(130, process.returncode)
            finally:
                if process.poll() is None:
                    process.terminate()

        self.assertEqual(5, len(self.transcript(table)))
        self.command("run", table)
        self.command("run", table)
        self.command("last-orders", table)
        table_info, *messages = self.transcript(table)
        self.assertTrue(table_info["closed"])
        self.assertEqual(
            ["proposal"] * 3 + ["note"] + ["reply"] * 3 + ["summary"],
            [row["kind"] for row in messages],
        )
        self.assertEqual([1, 2, 3], [row["id"] for row in messages[:3]])
        self.assertEqual(1, messages[3]["reply_to"])
        self.assertTrue(all("#1" in row["body"] and "Keep it local" in row["body"]
                            for row in messages[4:7]))
        rejected = self.command("post", table, "This table is closed.", check=False)
        self.assertEqual(1, rejected.returncode)

    def test_simultaneous_posts_are_preserved(self):
        table = self.command("open", "Concurrent writers").stdout.strip()
        posts = [
            subprocess.Popen(self.base + ["post", table, text], cwd=ROOT, env=self.env,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            for text in ("First note", "Second note")
        ]
        for process in posts:
            _, stderr = process.communicate(timeout=5)
            self.assertEqual(0, process.returncode, stderr)
        _, *messages = self.transcript(table)
        self.assertEqual({"First note", "Second note"}, {row["body"] for row in messages})
        self.assertLess(messages[0]["id"], messages[1]["id"])

    def test_unavailable_client_leaves_visible_gap(self):
        (self.work / "claude").write_text("#!/bin/sh\nexit 7\n", encoding="utf-8")
        table = self.command("open", "Continue after a client error").stdout.strip()
        self.command("run", table, "--rounds", "0")
        _, first, failed, last = self.transcript(table)
        self.assertEqual("proposal", first["kind"])
        self.assertEqual(("claude", "error"), (failed["author"], failed["kind"]))
        self.assertEqual(("opencode", "proposal"), (last["author"], last["kind"]))

    def llama_server(self, reply):
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                requests.append((self.path, self.headers.get("Authorization"), body))
                content = reply(body)
                if content is None:
                    return
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({"choices": [{"message": {"content": content}}]}).encode())

            def log_message(self, *_):
                pass

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.env["AGENTS_BAR_LLAMA_CPP_URL"] = f"http://127.0.0.1:{server.server_port}/v1"
        return requests

    def test_llama_cpp_detects_and_takes_all_turns(self):
        requests = self.llama_server(lambda _: "Keep the coordination local.")
        self.env["AGENTS_BAR_LLAMA_CPP_MODEL"] = "test-model"
        self.env["AGENTS_BAR_LLAMA_CPP_API_KEY"] = "test-key"
        self.assertIn("llama.cpp", self.command("agents").stdout.splitlines())
        table = self.command("open", "How do we coordinate?").stdout.strip()
        self.command("run", table, "--select-agents", "--until", "proposals", input_text="llama.cpp\n")
        note = "Keep the bar’s interrupted drafts recoverable."
        self.command("post", table, note)
        self.command("run", table)
        self.command("last-orders", table, "--agent", "llama.cpp")

        info, *messages = self.transcript(table)
        self.assertTrue(info["closed"])
        self.assertEqual([("llama.cpp", "proposal"), ("you", "note"),
                          ("llama.cpp", "reply"), ("llama.cpp", "summary")],
                         [(row["author"], row["kind"]) for row in messages])
        self.assertEqual(3, len(requests))
        for (path, auth, body), phase in zip(requests, ("proposal", "reply", "summary")):
            self.assertEqual("/v1/chat/completions", path)
            self.assertEqual("Bearer test-key", auth)
            self.assertEqual("test-model", body["model"])
            self.assertFalse(body["stream"])
            self.assertNotIn("tools", body)
            message, = body["messages"]
            self.assertEqual("user", message["role"])
            self.assertIn(f"Your turn is a {phase}", message["content"])
        self.assertIn(note, requests[1][2]["messages"][0]["content"])

    def test_llama_cpp_timeout_allows_the_next_client_to_run(self):
        release = threading.Event()

        def wait_for_release(_):
            release.wait(5)

        requests = self.llama_server(wait_for_release)
        self.addCleanup(release.set)
        table = self.command("open", "Continue after a timeout").stdout.strip()
        self.command("run", table, "--agents", "llama.cpp", "codex", "--rounds", "0", "--timeout", "1")
        _, failed, proposal = self.transcript(table)
        self.assertEqual(("llama.cpp", "error", "Timed out after 1s."),
                         (failed["author"], failed["kind"], failed["body"]))
        self.assertEqual(("codex", "proposal"), (proposal["author"], proposal["kind"]))
        (_, auth, body), = requests
        self.assertIsNone(auth)
        self.assertEqual("llama.cpp", body["model"])
