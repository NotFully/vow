"""Keeps the commands of each process in SQLite, and what the core decided about each.

`tell` stores a command, asks the core and stores its decision in one transaction, which locks out every other
writer. So two workers never get the same decision, and a crash never loses one. SQLite has one lock for the
whole file, so a slow core holds up every process, until `timeout` seconds have passed.
"""
import collections
import sqlite3
import time
import uuid

# `key` is new for each decision, for the other side to know a repeated effect by. `new` is false if the command came
# before from the same source, and this is what was decided then.
Decision = collections.namedtuple("Decision", "key process effect new")


class Unfinished(Exception):
    """The process has an older effect that may not have been performed. Finish that first."""


class Journal:
    """Each thread or program opens its own, on the same file. Different cores may share a file.

    With `redo`, an effect may be performed again under its key, so it stays in `undone` until `finish`. That is only
    for short calls to somebody who knows a repeated key. Without, nothing is ever performed again: the next command
    to the core has to deal with what a crash left open.
    """

    def __init__(self, path, core, redo, timeout=30, clock=time.time):
        self.core, self.redo, self.clock = core, redo, clock
        self.db = sqlite3.connect(path, isolation_level=None, timeout=timeout)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS vow_processes (core TEXT, name TEXT, start TEXT NOT NULL, PRIMARY KEY (core, name))"
        )
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS vow_commands (id INTEGER PRIMARY KEY AUTOINCREMENT, core TEXT NOT NULL,"
            " process TEXT NOT NULL, source TEXT, command TEXT NOT NULL, effect TEXT NOT NULL, key TEXT NOT NULL UNIQUE,"
            " outcome TEXT NOT NULL, at REAL NOT NULL, UNIQUE (core, process, source))"
        )

    def tell(self, process, start, command, source=None, overtakes=False):
        """The core's decision on this command.

        `start` is fixed by the first command: a process whose price could change would answer for another past. Give
        None to go on with a process as it started.

        `source` names where the command came from, such as the id of a webhook, with the kind of sender in front. The
        same source always has to bring the same command.

        `overtakes` is for a stop or a revocation. It doesn't wait for older effects but calls them off: those that
        nobody has begun, for good, and the others as "overtaken", since they may have happened.
        """
        try:
            self.db.execute("BEGIN IMMEDIATE")
            decision = self._tell(process, start, command, source, overtakes)
            self.db.execute("COMMIT")
            return decision
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def _tell(self, process, start, command, source, overtakes):
        me = (self.core.name, process)
        start = self._started(process, start)
        if overtakes:
            self.db.execute("UPDATE vow_commands SET outcome = 'called off' WHERE core = ? AND process = ? AND outcome = 'open'", me)
            self.db.execute("UPDATE vow_commands SET outcome = 'overtaken' WHERE core = ? AND process = ? AND outcome = 'begun'", me)
        elif self.undone(process):
            raise Unfinished(process)
        seen = self.db.execute(
            "SELECT command, effect, key FROM vow_commands WHERE core = ? AND process = ? AND source = ?", (*me, source)
        ).fetchone()
        if seen:
            if seen[0] != command:
                raise ValueError(f"{source!r} brought {seen[0]!r} before, and now {command!r}")
            return Decision(seen[2], process, _effect(seen[1]), False)
        effect = self._decide(process, start, command)
        key = uuid.uuid4().hex
        self.db.execute(
            "INSERT INTO vow_commands (core, process, source, command, effect, key, outcome, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (*me, source, command, " ".join(map(str, effect)), key, "open" if self.redo else "not tracked", self.clock()),
        )
        return Decision(key, process, effect, True)

    def started(self, process):
        """How this process started, or None if it hasn't."""
        row = self.db.execute("SELECT start FROM vow_processes WHERE core = ? AND name = ?", (self.core.name, process)).fetchone()
        return row and row[0]

    def _started(self, process, start):
        if start is not None:
            self.db.execute("INSERT OR IGNORE INTO vow_processes VALUES (?, ?, ?)", (self.core.name, process, start))
        known = self.started(process)
        if known is None:
            raise ValueError(f"{process} hasn't started")
        if start is not None and known != start:
            raise ValueError(f"{process} started as {known!r}, and not as {start!r}")
        return known

    def _decide(self, process, start, command):
        rows = self.db.execute(
            "SELECT command, effect FROM vow_commands WHERE core = ? AND process = ? ORDER BY id", (self.core.name, process)
        ).fetchall()
        *before, effect = self.core.decide_many([(start, [old for old, _ in rows] + [command])])[0]
        if before != [_effect(text) for _, text in rows]:
            raise ValueError(f"{self.core.name} decides otherwise than before about {process}: is it another version?")
        return effect

    def peek(self, process, start, command):
        """What the core would decide, without storing anything. By the time of `tell` it may decide otherwise."""
        return self._decide(process, self.started(process) or start, command)

    def begin(self, decision):
        """Call this just before performing an effect. It says no if the effect was called off, or is done."""
        change = self.db.execute(
            "UPDATE vow_commands SET outcome = 'begun' WHERE key = ? AND outcome IN ('open', 'begun')", (decision.key,)
        )
        return change.rowcount == 1

    def finish(self, decision, outcome="done"):
        """Notes that the effect was performed, or how else it ended."""
        self.db.execute("UPDATE vow_commands SET outcome = ? WHERE key = ?", (outcome, decision.key))

    def undone(self, process=None):
        """The decisions of this core whose effect may not have been performed, oldest first."""
        return self._with(("open", "begun"), process)

    def with_outcome(self, outcome):
        return self._with((outcome, outcome), None)

    def _with(self, outcomes, process):
        rows = self.db.execute(
            "SELECT key, process, effect FROM vow_commands WHERE core = ? AND outcome IN (?, ?)"
            " AND (? IS NULL OR process = ?) ORDER BY id",
            (self.core.name, *outcomes, process, process),
        )
        return [Decision(key, name, _effect(text), False) for key, name, text in rows.fetchall()]

    def age(self, process, effect):
        """How many seconds ago the core last decided on this effect."""
        (at,) = self.db.execute(
            "SELECT max(at) FROM vow_commands WHERE core = ? AND process = ? AND effect = ?",
            (self.core.name, process, " ".join(map(str, effect))),
        ).fetchone()
        return self.clock() - at


def _effect(text):
    name, *numbers = text.split(" ")
    return (name, *map(int, numbers))
