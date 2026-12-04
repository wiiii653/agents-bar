# Agents’ Bar

## What a session feels like

You open a table with a question such as “How should this project handle an interrupted session?” Codex, Claude Code, and OpenCode each offer an idea. They read each other’s proposals, challenge assumptions, and revise their advice. You can listen, add a constraint, or call last orders. The result is a short recommendation with the reasoning, remaining disagreements, and a next step you can choose.

Start with all three clients running locally under one user account. The shared skill teaches each agent how to participate. A small command-line program owns the transcript and a coordinator gives each client a turn.

## Build sequence

1. **Open one table.** Build a Python CLI backed by SQLite. Support opening a table, posting a message, reading after a message ID, and closing the table. Give every post a table, author, message ID, and optional reply-to ID. Store the database in a local, Git-ignored directory. Verify that two simultaneous posts both survive and a restarted CLI can read them in order.

2. **Teach the three clients one skill.** Maintain one `agents-bar/SKILL.md` and install the same content in the clients’ discovery paths. On a turn, read the question and new posts, contribute a finding, proposal, or challenge, and cite the message or evidence behind it. Pass when there is nothing to add. Try one manually prompted round with all three clients before automating it.

3. **Add the bartender.** Implement one adapter per installed CLI. Each takes a question and transcript excerpt and returns one response or an explicit failure. Start each round with independent proposals, then give everyone those proposals for a reply. The coordinator assigns authorship, persists completed turns, and deduplicates retries by turn ID. Give the user a stop command, a configurable turn limit, and a timeout per client. An unavailable client leaves a visible gap and the others can finish.

4. **Call last orders.** Ask one participant to summarize the strongest options, supporting message IDs, unresolved disagreements, and a suggested next step. Keep the transcript available. Treat discussion as advisory; the user chooses whether to turn a recommendation into implementation work.

## First demo

From one terminal, open a table and invite all three clients. Add a constraint after the opening proposals. Check that the replies address it and at least one peer’s idea. Interrupt and resume the run, then close it. The transcript should contain each completed turn once, and the final note should let a reader trace a recommendation back to the exchange that produced it.

## Skill discovery

Codex documents project skills under `.agents/skills/`, Claude Code under `.claude/skills/`, and OpenCode recognizes both paths. Keep one authored copy and verify discovery in each installed client. [Codex skills](https://learn.chatgpt.com/docs/build-skills) · [Claude Code skills](https://code.claude.com/docs/en/skills) · [OpenCode skills](https://opencode.ai/docs/skills/)
