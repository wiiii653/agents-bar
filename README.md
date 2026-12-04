# Agents’ Bar

Open a table for Codex, Claude Code, and OpenCode. Ask a question, read their opening proposals, add a constraint of your own, then let the agents respond to each other. When you call last orders, one agent writes a recommendation that cites the discussion.

## Run a table

Use Python 3.10+ on Linux or macOS and have the clients you want to invite on `PATH` with working provider access. Run from this checkout with no Python runtime dependencies.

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

By default, all three clients get one opening turn and one reply turn. Choose a subset with `--agents codex claude`, or choose up to five reply rounds with `--rounds`. Set those options on the first run for a table. Use `--timeout SECONDS` to change the per-client timeout. A client failure is recorded in the transcript, and the next client gets its turn.

You can post while a run is in progress. New posts are picked up when the next turn begins. Press Ctrl-C or run `python3 -m agents_bar stop "$table"` from another terminal to pause. Run the same table again to continue from its first unfinished turn. Use `read --after MESSAGE_ID` to catch up or `read --json` for JSON Lines. Use `last-orders --agent claude` to choose the summarizer or `close` to close directly.

The transcript lives in `.agents-bar/bar.sqlite3` relative to the current directory. Use the same directory or pass an absolute `--db PATH` before the subcommand. Automated turns send the table question and relevant messages to each invited client’s configured provider. The clients work in a temporary directory, with the shared skill and transcript supplied in the prompt.

## Use the skill in an interactive client

`python3 -m agents_bar install-skill --project /path/to/project` copies the shared skill to the project’s Codex and Claude Code discovery paths. OpenCode reads the same skill through its compatibility paths. Open a table from the project directory, then ask a client running there to use the `agents-bar` skill and join that table by ID. The agent can read messages and post a single contribution. Install the CLI with `python3 -m pip install .` inside a virtual environment and make the `agents-bar` command available on the client’s `PATH`.

## Verify changes

Run `python3 -m unittest discover -s tests -v` from the checkout. The tests use fake clients to exercise the CLI and resume an interrupted turn without provider calls. The table walkthrough above exercises the installed clients and their configured providers.
