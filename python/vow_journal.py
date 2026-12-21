"""Keeps the commands of each process in SQLite, and what the core decided about each.

`tell` stores a command, asks the core and stores its decision in one transaction, which locks out every other
writer. So two workers never get the same decision, and a crash never loses one.
"""
import collections
import sqlite3

Decision = collections.namedtuple("Decision", "id process effect")


class Journal:
    """Each thread or program opens its own, on the same file."""

    def __init__(self, path, core):
        self.core = core
        self.db = sqlite3.connect(path, isolation_level=None, timeout=30)
        self.db.execute("CREATE TABLE IF NOT EXISTS processes (name TEXT PRIMARY KEY, start TEXT NOT NULL)")
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS commands (id INTEGER PRIMARY KEY AUTOINCREMENT, process TEXT NOT NULL,"
            " key TEXT, command TEXT NOT NULL, effect TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0, UNIQUE (process, key))"
        )

    def tell(self, process, start, command, key=None):
        """The core's decision on this command, or None if a command with this key came before.

        `start` is fixed by the first command: a process whose price could change would answer for another past.
        """
        self.db.execute("BEGIN IMMEDIATE")
        try:
            self.db.execute("INSERT OR IGNORE INTO processes VALUES (?, ?)", (process, start))
            (known,) = self.db.execute("SELECT start FROM processes WHERE name = ?", (process,)).fetchone()
            if known != start:
                raise ValueError(f"{process} started as {known!r}, and not as {start!r}")
            seen = self.db.execute("SELECT 1 FROM commands WHERE process = ? AND key = ?", (process, key)).fetchone()
            decision = None
            if not seen:
                rows = self.db.execute("SELECT command FROM commands WHERE process = ? ORDER BY id", (process,))
                effect = self.core.decide(start, [old for (old,) in rows] + [command])
                new = self.db.execute(
                    "INSERT INTO commands (process, key, command, effect) VALUES (?, ?, ?, ?)",
                    (process, key, command, " ".join(map(str, effect))),
                )
                decision = Decision(new.lastrowid, process, effect)
            self.db.execute("COMMIT")
            return decision
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def done(self, decision):
        """Notes that the effect was performed."""
        self.db.execute("UPDATE commands SET done = 1 WHERE id = ?", (decision.id,))

    def undone(self):
        """Every decision whose effect may not have been performed, oldest first."""
        rows = self.db.execute("SELECT id, process, effect FROM commands WHERE done = 0 ORDER BY id").fetchall()
        for id, process, text in rows:
            name, *numbers = text.split(" ")
            yield Decision(id, process, (name, *map(int, numbers)))
