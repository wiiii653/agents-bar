import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import llama_cpp
from .store import MAX_BODY, Paused


DEFAULT_AGENTS = ("codex", "claude", "opencode")
COMMAND_AGENTS = (*DEFAULT_AGENTS, "grok", "gemini")
AGENTS = (*COMMAND_AGENTS, "llama.cpp")
SKILL = Path(__file__).parent / "skills" / "agents-bar" / "SKILL.md"


class ClientError(Exception):
    """A client could not contribute a turn."""


def _installation_directories(agent):
    home = Path.home()
    if agent == "grok":
        yield Path(os.environ.get("GROK_HOME") or home / ".grok") / "bin"
    if agent == "opencode":
        yield home / ".opencode/bin"
    for variable in ("NPM_CONFIG_PREFIX", "npm_config_prefix", "HOMEBREW_PREFIX", "BUN_INSTALL"):
        if prefix := os.environ.get(variable):
            yield Path(prefix) / "bin"
    if pnpm_home := os.environ.get("PNPM_HOME"):
        yield Path(pnpm_home)
    for directory in (".local/bin", "bin", ".bun/bin", ".volta/bin", ".npm-global/bin"):
        yield home / directory
    for directory in ("/usr/local/bin", "/usr/bin", "/bin", "/opt/homebrew/bin",
                      "/home/linuxbrew/.linuxbrew/bin", "/snap/bin"):
        yield Path(directory)


def _find_executable(agent):
    if executable := shutil.which(agent):
        return Path(executable).absolute()
    for directory in _installation_directories(agent):
        candidate = directory / agent
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate.absolute()
    return None


def installed_agents():
    available = {agent: path for agent in COMMAND_AGENTS
                 if (path := _find_executable(agent)) is not None}
    if url := os.environ.get(llama_cpp.URL_ENV):
        available["llama.cpp"] = url
    return available


def _opencode_config():
    return {
        "permission": {"*": "deny"},
        "permissions": [{"action": "*", "resource": "*", "effect": "deny"}],
        "policies": [{"action": "tool.use", "resource": "*", "effect": "deny"}],
    }


def _launch(agent, prompt, directory):
    if agent == "llama.cpp":
        return [sys.executable, "-I", llama_cpp.__file__], prompt
    if agent == "codex":
        return [
            "codex", "--ask-for-approval", "never", "exec", "--ephemeral",
            "--skip-git-repo-check", "--sandbox", "read-only", "--ignore-user-config", "--ignore-rules",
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
    if agent == "grok":
        return [
            "grok", "--no-memory", "--no-subagents", "--disable-web-search",
            "--tools", "read_file", "--disallowed-tools", "read_file", "--deny", "Read",
            "--deny", "MCPTool", "--output-format", "json", "-p", prompt,
        ], ""
    if agent == "gemini":
        return [
            "gemini", "--approval-mode", "default", "--extensions", "none",
            "--allowed-mcp-server-names", "agents-bar-no-mcp",
            "--output-format", "json", "-p", prompt,
        ], ""
    config = _opencode_config()
    (directory / "opencode.json").write_text(json.dumps(config), encoding="utf-8")
    return ["opencode", "run", "--standalone", "--archived", "--format", "json", "--", prompt], ""


def _client_env(agent, directory):
    if agent == "grok":
        if not os.environ.get("XAI_API_KEY"):
            raise ClientError("Set XAI_API_KEY to run Grok Build at this table.")
        env = {**os.environ, "GROK_HOME": str(directory / ".grok"), "GROK_DISABLE_AUTOUPDATER": "1"}
        # Grok can also load settings from other clients' home directories.
        for client in ("CURSOR", "CLAUDE"):
            for setting in ("SKILLS", "RULES", "AGENTS", "MCPS", "HOOKS"):
                env[f"GROK_{client}_{setting}_ENABLED"] = "0"
        return env
    if agent == "gemini":
        if not os.environ.get("GEMINI_API_KEY"):
            raise ClientError("Set GEMINI_API_KEY to run Gemini CLI at this table.")
        config = directory / ".gemini"
        policies = config / "policies"
        policies.mkdir(parents=True)
        (policies / "discussion.toml").write_text(
            '[[rule]]\ntoolName = "*"\ndecision = "deny"\npriority = 999\n', encoding="utf-8",
        )
        (config / "settings.json").write_text(json.dumps({
            "security": {"auth": {"selectedType": "gemini-api-key"}},
            "hooksConfig": {"enabled": False},
        }), encoding="utf-8")
        return {**os.environ, "GEMINI_CLI_HOME": str(directory)}
    return None


def _reply(agent, stdout, directory):
    try:
        if agent == "codex":
            result = (directory / "reply.txt").read_text(encoding="utf-8")
        elif agent == "llama.cpp":
            result = json.loads(stdout)["choices"][0]["message"]["content"]
        elif agent in {"claude", "grok", "gemini"}:
            event = json.loads(stdout)
            if event.get("is_error") or event.get("error") or event.get("type") == "error":
                raise ClientError(f"{agent} reported an unsuccessful turn.")
            if agent == "grok":
                result = event.get("text", event.get("result"))
            else:
                result = event.get("response" if agent == "gemini" else "result")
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
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError) as error:
        raise ClientError("The client did not return a readable reply.") from error
    if not isinstance(result, str) or not result.strip():
        raise ClientError("The client returned an empty reply.")
    result = result.strip()
    if len(result) > MAX_BODY:
        result = result[:MAX_BODY - 1] + "…"
    return result


def ask(agent, prompt, timeout, stopped):
    executable = sys.executable if agent == "llama.cpp" else _find_executable(agent)
    if executable is None:
        raise ClientError(f"Could not start {agent}: executable not found.")
    with tempfile.TemporaryDirectory(prefix="agents-bar-") as temporary:
        directory = Path(temporary)
        env = _client_env(agent, directory)
        command, input_text = _launch(agent, prompt, directory)
        command[0] = str(executable)
        try:
            process = subprocess.Popen(
                command, cwd=directory, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, start_new_session=True, env=env,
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
            if agent == "llama.cpp" and process.returncode == 1 and stderr:
                raise ClientError(stderr.decode(errors="replace").strip())
            diagnostics = (stderr + stdout).lower()
            detail = ""
            if any(hint in diagnostics for hint in (b"not logged in", b"login required", b"unauthorized", b"authentication")):
                detail = " Check the client's login."
            elif any(hint in diagnostics for hint in (b"read-only file system", b"permission denied")):
                detail = " Check the client's access to its local data directory."
            raise ClientError(f"{agent} exited with status {process.returncode}.{detail}")
        return _reply(agent, stdout.decode(errors="replace"), directory)
