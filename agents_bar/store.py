import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path


class BarError(Exception):
    """A problem the user can resolve at the command line."""


class Paused(BarError):
    """The user stopped the current run."""


SCHEMA = """
CREATE TABLE IF NOT EXISTS tables (
    id INTEGER PRIMARY KEY,
    topic TEXT NOT NULL,
    closed INTEGER NOT NULL DEFAULT 0,
    stop_version INTEGER NOT NULL DEFAULT 0,
    roster TEXT,
    rounds INTEGER
);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY,
    table_id INTEGER NOT NULL REFERENCES tables(id),
    author TEXT NOT NULL,
    kind TEXT NOT NULL,
    body TEXT NOT NULL,
    reply_to INTEGER,
    turn TEXT,
    UNIQUE (table_id, turn)
);
CREATE INDEX IF NOT EXISTS table_messages ON messages(table_id, id);
"""

MAX_BODY = 6000


class Store:
    def __init__(self, path):
        self.path = Path(path).resolve()
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with self.connect() as db:
            db.executescript(SCHEMA)

    @contextmanager
    def connect(self, *, write=False):
        db = sqlite3.connect(self.path, isolation_level=None, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys = ON")
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
            db.commit()
        finally:
            db.close()

    @staticmethod
    def _table(db, table_id, *, open_only=False):
        table = db.execute("SELECT * FROM tables WHERE id = ?", (table_id,)).fetchone()
        if table is None:
            raise BarError(f"Table {table_id} does not exist.")
        if open_only and table["closed"]:
            raise BarError(f"Table {table_id} is closed.")
        return table

    def table(self, table_id):
        with self.connect() as db:
            return self._table(db, table_id)

    def tables(self):
        with self.connect() as db:
            return db.execute("SELECT * FROM tables ORDER BY id DESC").fetchall()

    def open(self, topic):
        with self.connect(write=True) as db:
            return db.execute("INSERT INTO tables (topic) VALUES (?)", (topic,)).lastrowid

    def read(self, table_id, after=0):
        with self.connect() as db:
            self._table(db, table_id)
            return db.execute(
                "SELECT * FROM messages WHERE table_id = ? AND id > ? ORDER BY id",
                (table_id, after),
            ).fetchall()

    def read_for_turn(self, table_id, phase):
        with self.connect() as db:
            recent = db.execute(
                """SELECT * FROM messages WHERE table_id = ?
                   AND (? != 'proposal' OR kind = 'note' AND author = 'you')
                   ORDER BY id DESC LIMIT 20""",
                (table_id, phase),
            ).fetchall()
            opening = db.execute(
                """SELECT * FROM messages WHERE table_id = ? AND kind = 'proposal'
                   UNION ALL
                   SELECT * FROM messages WHERE id = (
                       SELECT MAX(id) FROM messages WHERE table_id = ?
                       AND kind = 'note' AND author = 'you'
                   )""",
                (table_id, table_id),
            ).fetchall() if phase != "proposal" else []
            rows = {row["id"]: row for row in recent + opening}
            return [rows[message_id] for message_id in sorted(rows)]

    def save(self, table_id, author, kind, body, *, reply_to=None, turn=None,
             stop_version=None, close=False):
        with self.connect(write=True) as db:
            table = self._table(db, table_id, open_only=True)
            if stop_version is not None and table["stop_version"] != stop_version:
                raise Paused("Run paused. Start it again to resume.")
            if reply_to is not None and not db.execute(
                "SELECT 1 FROM messages WHERE table_id = ? AND id = ?", (table_id, reply_to)
            ).fetchone():
                raise BarError(f"Message #{reply_to} is outside this table.")
            result = db.execute(
                """INSERT INTO messages (table_id, author, kind, body, reply_to, turn)
                   VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(table_id, turn) DO NOTHING""",
                (table_id, author, kind, body, reply_to, turn),
            )
            if close:
                db.execute("UPDATE tables SET closed = 1 WHERE id = ?", (table_id,))
            return result.lastrowid if result.rowcount else None

    def completed_turns(self, table_id):
        with self.connect() as db:
            return {row[0] for row in db.execute(
                "SELECT turn FROM messages WHERE table_id = ? AND turn IS NOT NULL", (table_id,)
            )}

    def configure(self, table_id, agents, rounds, defaults):
        with self.connect(write=True) as db:
            table = self._table(db, table_id, open_only=True)
            if table["roster"] is not None:
                roster = json.loads(table["roster"])
                if agents is not None and agents != roster:
                    raise BarError("Use the original agent roster when resuming this table.")
                if rounds is not None and rounds != table["rounds"]:
                    raise BarError("Use the original reply-round count when resuming this table.")
                return roster, table["rounds"]
            roster = agents or defaults
            reply_rounds = rounds if rounds is not None else 1
            db.execute("UPDATE tables SET roster = ?, rounds = ? WHERE id = ?",
                       (json.dumps(roster), reply_rounds, table_id))
            return roster, reply_rounds

    def stop(self, table_id, *, close=False):
        with self.connect(write=True) as db:
            self._table(db, table_id, open_only=True)
            db.execute(
                "UPDATE tables SET stop_version = stop_version + 1, closed = ? WHERE id = ?",
                (int(close), table_id),
            )
