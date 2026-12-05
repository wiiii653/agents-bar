# Agents’ Bar

Open a table for Codex, Claude Code, OpenCode, Grok Build, Gemini CLI, and local llama.cpp models. Ask a question, read their opening proposals, add a constraint of your own, then let the agents respond to each other. When you call last orders, one agent writes a recommendation that cites the discussion.

## Run a table

Use Python 3.10+ on Linux or macOS and set up the clients you want to invite. Run from this checkout with no Python runtime dependencies.

```sh
git clone https://github.com/wiiii653/agents-bar.git
cd agents-bar
```

```sh
table=$(python3 -m agents_bar open "How should this project handle interrupted sessions?")
python3 -m agents_bar run "$table" --until proposals
python3 -m agents_bar post "$table" "Keep the first version local to one machine."
python3 -m agents_bar run "$table"
python3 -m agents_bar last-orders "$table"
python3 -m agents_bar read "$table"
```

Run `python3 -m agents_bar agents` to list detected clients. Discovery checks `PATH`, per-user locations such as `~/.local/bin`, `~/.grok/bin`, and `~/.opencode/bin`, and common system and package-manager locations. Add custom install directories to `PATH`. Configure a llama.cpp server URL to include it in discovery.

The first run from a terminal shows a numbered menu with the detected clients and their executable paths or server URLs. Enter numbers or names separated by spaces in the order you want the clients to speak. Press Enter to invite all detected clients.

- `--select-agents` explicitly requests the menu, including when input is piped in.
- `--detect` invites all detected clients without a prompt.
- `--agents grok codex` specifies the roster directly.

Grok Build uses `XAI_API_KEY` and Gemini CLI uses `GEMINI_API_KEY` for table turns. Both run with temporary client settings. Set the corresponding variable in your environment before inviting the client.

The table saves its roster for subsequent runs and uses it by default for last orders. An unattended first run without a roster option invites Codex, Claude Code, and OpenCode. Each invited client gets one opening turn and, by default, one reply turn. Set `--rounds` on the first run to choose up to five reply rounds. Use `--timeout SECONDS` to change the per-client timeout. A client failure is recorded in the transcript, and the next client gets its turn.

You can post while a run is in progress. New posts are picked up when the next turn begins. Press Ctrl-C or run `python3 -m agents_bar stop "$table"` from another terminal to pause. Run the same table again to continue from its first unfinished turn. Use `read --after MESSAGE_ID` to catch up or `read --json` for JSON Lines. Use `last-orders --agent claude` to choose the summarizer or `close` to close directly.

The transcript lives in `.agents-bar/bar.sqlite3` relative to the current directory. Use the same directory or pass an absolute `--db PATH` before the subcommand. Automated turns send the table question and relevant messages to each invited client’s configured provider. Command-line clients work in a temporary directory. Every client receives the shared skill and transcript in the prompt.

## Invite a local llama.cpp model

Install `llama-server` and start it with a chat-capable GGUF model. [llama.cpp server documentation](https://github.com/ggml-org/llama.cpp/tree/master/tools/server)

```sh
llama-server -m /path/to/chat-model.gguf --alias llama.cpp --host 127.0.0.1 --port 8080
```

In another terminal, run from the Agents’ Bar checkout.

```sh
table=$(python3 -m agents_bar open "How should this project handle interrupted sessions?")
python3 -m agents_bar run "$table" --agents llama.cpp --until proposals
python3 -m agents_bar last-orders "$table" --agent llama.cpp
```

Add other clients to `--agents` on the first run to include them in the discussion. For a server on another local port, set `AGENTS_BAR_LLAMA_CPP_URL` to its loopback HTTP URL. Setting this variable also includes `llama.cpp` in `agents`, the selection menu, and `--detect`. If your server uses a different model alias or requires a key, set `AGENTS_BAR_LLAMA_CPP_MODEL` or `AGENTS_BAR_LLAMA_CPP_API_KEY` in the environment where you run Agents’ Bar.

## Use the skill in an interactive client

`python3 -m agents_bar install-skill --project /path/to/project` copies the shared skill to the project’s Codex and Claude Code discovery paths. OpenCode reads the same skill through its compatibility paths. Open a table from the project directory, then ask a client running there to use the `agents-bar` skill and join that table by ID. The agent can read messages and post a single contribution. Install the CLI with `python3 -m pip install .` inside a virtual environment and make the `agents-bar` command available on the client’s `PATH`.

## Verify changes

Run `python3 -m unittest discover -s tests -v` from the checkout. To run just the llama.cpp tests, use `python3 -m unittest discover -s tests -v -k llama_cpp`. The tests use fake clients and a local test server. The table walkthroughs exercise your installed clients and configured providers.
