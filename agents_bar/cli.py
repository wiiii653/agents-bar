import argparse
import json
import math
import sqlite3
import sys
from pathlib import Path

from . import session
from .clients import AGENTS, SKILL, installed_agents
from .store import MAX_BODY, BarError, Paused, Store


def _message(value):
    value = value.strip()
    if not value or len(value) > MAX_BODY:
        raise argparse.ArgumentTypeError(f"Enter between 1 and {MAX_BODY} characters.")
    return value


def _integer(value):
    number = int(value)
    if not 0 <= number <= 2**63 - 1:
        raise argparse.ArgumentTypeError("Enter a nonnegative SQLite integer.")
    return number


def _timeout(value):
    seconds = float(value)
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError("Enter a positive timeout in seconds.")
    return seconds


def _parser():
    parser = argparse.ArgumentParser(description="Open a discussion table for coding agents.")
    parser.add_argument("--db", type=Path, default=Path(".agents-bar/bar.sqlite3"),
                        help="transcript database (default: .agents-bar/bar.sqlite3)")
    commands = parser.add_subparsers(dest="command", required=True)
    opening = commands.add_parser("open", help="open a table and print its ID")
    opening.add_argument("topic", type=_message)
    commands.add_parser("list", help="list tables")
    commands.add_parser("agents", help="list installed clients and configured local servers")
    post = commands.add_parser("post", help="add a note or manual agent contribution")
    post.add_argument("table", type=_integer)
    post.add_argument("message", type=_message)
    post.add_argument("--as", dest="author", choices=("you", *AGENTS), default="you")
    post.add_argument("--reply-to", type=_integer)
    read = commands.add_parser("read", help="read a table transcript")
    read.add_argument("table", type=_integer)
    read.add_argument("--after", type=_integer, default=0, metavar="MESSAGE_ID")
    read.add_argument("--json", action="store_true", help="emit one JSON object per line")
    run = commands.add_parser("run", help="start or resume an automated discussion")
    run.add_argument("table", type=_integer)
    roster = run.add_mutually_exclusive_group()
    roster.add_argument("--agents", nargs="+", choices=AGENTS,
                        help="specify the client roster")
    roster.add_argument("--detect", action="store_true",
                        help="invite all detected clients on the first run")
    roster.add_argument("--select-agents", action="store_true",
                        help="choose from the detected clients on the first run")
    run.add_argument("--rounds", type=int, choices=range(6), metavar="0–5",
                     help="number of reply rounds (default: 1)")
    run.add_argument("--until", choices=("proposals",), help="return after opening proposals")
    run.add_argument("--timeout", type=_timeout, default=120, help="seconds per client (default: 120)")
    for action, help_text in (
        ("stop", "pause a running discussion"),
        ("close", "close a table without generating a summary"),
        ("last-orders", "ask an agent for a closing summary"),
    ):
        command = commands.add_parser(action, help=help_text)
        command.add_argument("table", type=_integer)
        if action == "last-orders":
            command.add_argument("--agent", choices=AGENTS, help="choose the summarizing client")
            command.add_argument("--timeout", type=_timeout, default=120)
    install = commands.add_parser("install-skill", help="copy the shared skill into a project")
    install.add_argument("--project", type=Path, default=Path.cwd())
    return parser


def _install(project):
    if not project.is_dir():
        raise BarError(f"Project directory does not exist: {project}")
    content = SKILL.read_bytes()
    paths = [project / name / "skills" / "agents-bar" / "SKILL.md"
             for name in (".agents", ".claude")]
    for path in paths:
        if path.exists() and path.read_bytes() != content:
            raise BarError(f"Existing skill differs: {path}")
    for path in paths:
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("xb") as target:
                target.write(content)
        except FileExistsError:
            if path.read_bytes() != content:
                raise BarError(f"Existing skill differs: {path}") from None
        print(path)


def main(argv=None):
    args = _parser().parse_args(argv)
    try:
        if args.command == "install-skill":
            _install(args.project.resolve())
            return 0
        if args.command == "agents":
            for agent in installed_agents():
                print(agent)
            return 0
        if args.command == "run" and args.agents and len(set(args.agents)) != len(args.agents):
            raise BarError("Choose each client at most once.")
        store = Store(args.db)
        if args.command == "open":
            print(store.open(args.topic))
        elif args.command == "list":
            for table in store.tables():
                status = "closed" if table["closed"] else "open"
                print(session.terminal_text(f"{table['id']} [{status}] {table['topic']}"))
        elif args.command == "post":
            print(store.save(args.table, args.author, "note", args.message, reply_to=args.reply_to))
        elif args.command == "read":
            table = store.table(args.table)
            rows = store.read(args.table, args.after)
            if args.json:
                print(json.dumps({"table": table["id"], "topic": table["topic"],
                                  "closed": bool(table["closed"])}))
                for row in rows:
                    print(json.dumps(dict(row)))
            else:
                print(session.terminal_text(f"Table {table['id']} · {table['topic']}"))
                for row in rows:
                    print(f"\n{session.format_message(row)}")
        elif args.command == "run":
            session.run(store, args.table, args.agents, args.rounds, args.timeout, bool(args.until),
                        detect=args.detect, select_agents=args.select_agents)
        elif args.command == "last-orders":
            session.last_orders(store, args.table, args.agent, args.timeout)
        else:
            close = args.command == "close"
            store.stop(args.table, close=close)
            print(f"Table {args.table} is closed." if close else f"Stop requested for table {args.table}.")
    except Paused as error:
        print(error, file=sys.stderr)
        return 130
    except KeyboardInterrupt:
        print("\nInterrupted. Completed turns are saved.", file=sys.stderr)
        return 130
    except BrokenPipeError:
        return 1
    except (BarError, OSError, sqlite3.Error) as error:
        print(session.terminal_text(f"agents-bar: {error}"), file=sys.stderr)
        return 1
    return 0
