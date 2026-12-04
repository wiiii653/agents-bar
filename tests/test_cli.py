import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path


FAKE_CLIENT = """#!/usr/bin/env python3
import json
import os
import sys
import time
from pathlib import Path

agent = Path(sys.argv[0]).name
prompt = sys.argv[-1] if agent == "opencode" else sys.stdin.read()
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
    assert len(proposals) == 3
    latest_note = [message for message in messages if message["author"] == "you"][-1]
    reply = 'Revise #' + str(proposals[0]['id']) + ' for ' + latest_note['text']
else:
    reply = "Recommendation based on #1."
if agent == "codex":
    Path(sys.argv[sys.argv.index("--output-last-message") + 1]).write_text(reply)
elif agent == "claude":
    print(json.dumps({"result": reply, "is_error": False}))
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
        self.env = {**os.environ, "PATH": f"{self.work}{os.pathsep}{os.environ['PATH']}"}
        for agent in ("codex", "claude", "opencode"):
            client = self.work / agent
            client.write_text(FAKE_CLIENT, encoding="utf-8")
            client.chmod(0o700)

    def command(self, *args, check=True):
        return subprocess.run(
            self.base + list(args), cwd=ROOT, env=self.env, capture_output=True,
            text=True, timeout=10, check=check,
        )

    def transcript(self, table):
        return [json.loads(line) for line in self.command("read", table, "--json").stdout.splitlines()]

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
