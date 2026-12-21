"""Keeps the commands of each process in SQLite, and what the core decided about each.

`tell` stores a command, asks the core and stores its decision in one transaction, which locks out every other
writer. So two workers never get the same decision, and a crash never loses one. SQLite has one lock for the
whole file, so a slow core holds up every process, until `timeout` seconds have passed.
"""
import collections
import sqlite3
import uuid

# `key` is new for each decision, for the other side to know a repeated effect by.
Decision = collections.namedtuple("Decision", "key process effect")


class Unfinished(Exception):
    """The process has an older effect that may not have been performed. Finish that first."""


class Journal:
    """Each thread or program opens its own, on the same file.

    With `redo`, an effect may be performed again under its key, so it stays in `undone` until `finish`. Without,
    nothing is ever performed again: the next command to the core has to deal with what a crash left open.
    """

    def __init__(self, path, core, redo, timeout=30):
        self.core, self.redo = core, redo
        self.db = sqlite3.connect(path, isolation_level=None, timeout=timeout)
        self.db.execute("CREATE TABLE IF NOT EXISTS processes (name TEXT PRIMARY KEY, start TEXT NOT NULL)")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS commands (id INTEGER PRIMARY KEY AUTOINCREMENT, process TEXT NOT NULL,"
            " source TEXT, command TEXT NOT NULL, effect TEXT NOT NULL, key TEXT NOT NULL UNIQUE,"
            " outcome TEXT, UNIQUE (process, source))"
        )

    def tell(self, process, start, command, source=None):
        """The core's decision on this command, or None if it came before.

        `source` names where the command came from, such as the id of a webhook. The same source always has to
        bring the same command. `start` is fixed by the first command: a process whose price could change would
        answer for another past.
        """
        self.db.execute("BEGIN IMMEDIATE")
        try:
            decision = self._tell(process, start, command, source)
            self.db.execute("COMMIT")
            return decision
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def _tell(self, process, start, command, source):
        self.db.execute("INSERT OR IGNORE INTO processes VALUES (?, ?)", (process, start))
        (known,) = self.db.execute("SELECT start FROM processes WHERE name = ?", (process,)).fetchone()
        if known != start:
            raise ValueError(f"{process} started as {known!r}, and not as {start!r}")
        if self.undone(process):
            raise Unfinished(process)
        seen = self.db.execute("SELECT command FROM commands WHERE process = ? AND source = ?", (process, source)).fetchone()
        if seen:
            if seen[0] != command:
                raise ValueError(f"{source!r} brought {seen[0]!r} before, and now {command!r}")
            return None
        rows = self.db.execute("SELECT command FROM commands WHERE process = ? ORDER BY id", (process,))
        effect = self.core.decide(start, [old for (old,) in rows] + [command])
        key = uuid.uuid4().hex
        self.db.execute(
            "INSERT INTO commands (process, source, command, effect, key, outcome) VALUES (?, ?, ?, ?, ?, ?)",
            (process, source, command, " ".join(map(str, effect)), key, None if self.redo else "not tracked"),
        )
        return Decision(key, process, effect)

    def finish(self, decision, outcome="done"):
        """Notes that the effect was performed, or how else it ended."""
        self.db.execute("UPDATE commands SET outcome = ? WHERE key = ?", (outcome, decision.key))

    def undone(self, process=None):
        """The decisions whose effect may not have been performed, oldest first."""
        rows = self.db.execute(
            "SELECT key, process, effect FROM commands WHERE outcome IS NULL AND (?1 IS NULL OR process = ?1) ORDER BY id",
            (process,),
        )
        return [Decision(key, name, _effect(text)) for key, name, text in rows.fetchall()]

    def with_outcome(self, outcome):
        rows = self.db.execute("SELECT key, process, effect FROM commands WHERE outcome = ? ORDER BY id", (outcome,))
        return [Decision(key, name, _effect(text)) for key, name, text in rows.fetchall()]


def _effect(text):
    name, *numbers = text.split(" ")
    return (name, *map(int, numbers))
