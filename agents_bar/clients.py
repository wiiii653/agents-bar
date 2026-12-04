import json
import os
import signal
import subprocess
import tempfile
import time
from pathlib import Path

from .store import MAX_BODY, Paused


AGENTS = ("codex", "claude", "opencode")
SKILL = Path(__file__).parent / "skills" / "agents-bar" / "SKILL.md"


class ClientError(Exception):
    """A client could not contribute a turn."""


def _opencode_config():
    return {
        "permission": {"*": "deny"},
        "permissions": [{"action": "*", "resource": "*", "effect": "deny"}],
        "policies": [{"action": "tool.use", "resource": "*", "effect": "deny"}],
    }


def _launch(agent, prompt, directory):
    if agent == "codex":
        return [
            "codex", "--ask-for-approval", "never", "exec", "--ephemeral",
            "--skip-git-repo-check", "--sandbox", "read-only", "--ignore-user-config",
            "-c", "features.shell_tool=false", "-c", 'web_search="disabled"',
            "--output-last-message", str(directory / "reply.txt"), "-",
        ], prompt
    if agent == "claude":
        return [
            "claude", "--print", "--output-format", "json", "--no-session-persistence",
            "--settings", '{"disableAllHooks":true}', "--setting-sources", "",
            "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}',
            "--tools", "",
        ], prompt
    config = _opencode_config()
    (directory / "opencode.json").write_text(json.dumps(config), encoding="utf-8")
    return ["opencode", "run", "--standalone", "--archived", "--format", "json", "--", prompt], ""


def _reply(agent, stdout, directory):
    try:
        if agent == "codex":
            result = (directory / "reply.txt").read_text(encoding="utf-8")
        elif agent == "claude":
            event = json.loads(stdout)
            if event.get("is_error"):
                raise ClientError("Claude reported an unsuccessful turn.")
            result = event.get("result")
        else:
            parts = []
            for line in stdout.splitlines():
                if not line.startswith("{"):
                    continue
                event = json.loads(line)
                if event.get("type") == "error":
                    raise ClientError("OpenCode reported an unsuccessful turn.")
                if event.get("type") == "text":
                    parts.append(event["part"]["text"])
            result = "\n".join(parts)
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
        raise ClientError("The client did not return a readable reply.") from error
    if not isinstance(result, str) or not result.strip():
        raise ClientError("The client returned an empty reply.")
    result = result.strip()
    if len(result) > MAX_BODY:
        result = result[:MAX_BODY - 1] + "…"
    return result


def ask(agent, prompt, timeout, stopped):
    with tempfile.TemporaryDirectory(prefix="agents-bar-") as temporary:
        directory = Path(temporary)
        command, input_text = _launch(agent, prompt, directory)
        try:
            process = subprocess.Popen(
                command, cwd=directory, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, start_new_session=True,
            )
        except OSError as error:
            raise ClientError(f"Could not start {agent}: {error.strerror}.") from error

        deadline = time.monotonic() + timeout
        pending = input_text.encode()
        try:
            while True:
                if stopped():
                    raise Paused("Run paused. Start it again to resume.")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ClientError(f"Timed out after {timeout:g}s.")
                try:
                    stdout, stderr = process.communicate(pending, timeout=min(remaining, 0.25))
                    break
                except subprocess.TimeoutExpired:
                    pending = None
        except BaseException:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.communicate()
            raise

        if process.returncode:
            diagnostics = (stderr + stdout).lower()
            detail = ""
            if any(hint in diagnostics for hint in (b"not logged in", b"login required", b"unauthorized", b"authentication")):
                detail = " Check the client's login."
            elif any(hint in diagnostics for hint in (b"read-only file system", b"permission denied")):
                detail = " Check the client's access to its local data directory."
            raise ClientError(f"{agent} exited with status {process.returncode}.{detail}")
        return _reply(agent, stdout.decode(errors="replace"), directory)
