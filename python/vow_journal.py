"""Keeps the commands of each process in SQLite, and what the core decided about each.

`tell` stores a command, asks the core and stores its decision in one transaction, which locks out every other
writer. So two workers never get the same decision, and a crash never loses one. SQLite has one lock for the
whole file, so a slow core holds up every process, until `timeout` seconds have passed. `vow_postgres.py` has the same
journal in Postgres, which locks only the job or order at hand.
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

    With `redo`, an effect may be performed again under its key, so it stays in `undone` until `finish`, and holds up
    newer commands. That is only for short calls to somebody who knows a repeated key. Without, `begin` says yes only
    once, nothing is ever performed again, and newer commands to the core have to deal with what a crash left open.

    `performs` names the effects that the host performs, such as {"send_back"}. The others are only answers, and are
    never undone. Without `redo`, give it, or `undone` can't show an effect that was decided on and never begun.
    """

    VERSION = 4

    def __init__(self, path, core, redo, timeout=30, clock=time.time, performs=None):
        self.core, self.redo, self.clock, self.performs = core, redo, clock, performs
        self.db = sqlite3.connect(path, isolation_level=None, timeout=timeout)
        self._in_transaction(self._prepare)

    def _prepare(self):
        tables = {name for (name,) in self.db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if "vow_version" not in tables:
            old = {"process", "effect"} <= {row[1] for row in self.db.execute("PRAGMA table_info(commands)")}
            if old or "vow_commands" in tables:
                # An older journal would look empty, and everything in it would be done again.
                raise ValueError("another version of this journal wrote this file")
            self._create("INTEGER PRIMARY KEY AUTOINCREMENT")
        self._check_version()

    def _create(self, number):
        self._run("CREATE TABLE vow_version (version INTEGER NOT NULL)")
        self._run("INSERT INTO vow_version VALUES (?)", (self.VERSION,))
        self._run("CREATE TABLE vow_processes (core TEXT, name TEXT, start TEXT NOT NULL, PRIMARY KEY (core, name))")
        self._run(
            f"CREATE TABLE vow_commands (id {number}, core TEXT NOT NULL,"
            " process TEXT NOT NULL, source TEXT, command TEXT NOT NULL, effect TEXT NOT NULL, key TEXT NOT NULL UNIQUE,"
            " outcome TEXT NOT NULL, at DOUBLE PRECISION NOT NULL, UNIQUE (core, process, source))"
        )
        self._run("CREATE INDEX vow_by_process ON vow_commands (core, process, id)")
        self._run("CREATE INDEX vow_by_outcome ON vow_commands (core, outcome, process)")

    def _check_version(self):
        (version,) = self._run("SELECT version FROM vow_version").fetchone()
        if version != self.VERSION:
            raise ValueError(f"version {version} of this journal wrote this, and this is version {self.VERSION}")

    def _run(self, query, values=()):
        return self.db.execute(query, values)

    def _lock(self, process):
        """The transaction has locked the whole file already."""

    def _in_transaction(self, action):
        try:
            self.db.execute("BEGIN IMMEDIATE")
            result = action()
            self.db.execute("COMMIT")
            return result
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def tell(self, process, start, command, source=None, overtakes=None, ends=None):
        """The core's decision on this command.

        `start` is fixed by the first command: a process whose price could change would answer for another past. Give
        None to go on with a process as it started.

        `source` names where the command came from, such as the id of a webhook, with the kind of sender in front. The
        same source always has to bring the same command.

        `overtakes` is for a stop or a revocation, and names the answer that means yes to it, such as "revoked". If the
        core gives that answer, older effects are called off: those that nobody has begun, for good, and the others as
        "overtaken", since they may have happened or may still happen. If it doesn't, nothing is called off.

        `ends` is for a command that says how an older effect went: that decision, and its outcome for each answer of
        the core, such as (decision, {"done": "done"}). It is noted together with the command, so a crash can't come
        between them. After an answer that isn't named, the outcome stays as it was.
        """

        def action():
            decision = self._tell(process, start, command, source, overtakes)
            if ends and decision.new and decision.effect[0] in ends[1]:
                self.finish(ends[0], ends[1][decision.effect[0]])
            return decision

        return self._in_transaction(action)

    def _tell(self, process, start, command, source, overtakes):
        me = (self.core.name, process)
        start = self._started(process, start)
        seen = self._run(
            "SELECT command, effect, key FROM vow_commands WHERE core = ? AND process = ? AND source = ?", (*me, source)
        ).fetchone()
        if seen and seen[0] != command:
            raise ValueError(f"{source!r} brought {seen[0]!r} before, and now {command!r}")
        effect = _effect(seen[1]) if seen else self._decide(process, start, command)
        if overtakes and effect[0] == overtakes and not seen:
            change = "UPDATE vow_commands SET outcome = ? WHERE core = ? AND process = ? AND outcome = ?"
            self._run(change, ("called off", *me, "open"))
            self._run(change, ("overtaken", *me, "begun"))
        elif self.redo and self.undone(process):
            raise Unfinished(process)
        if seen:
            return Decision(seen[2], process, effect, False)
        key = uuid.uuid4().hex
        outcome = "open" if self.performs is None or effect[0] in self.performs else "answer"
        self._run(
            "INSERT INTO vow_commands (core, process, source, command, effect, key, outcome, at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (*me, source, command, " ".join(map(str, effect)), key, outcome, self.clock()),
        )
        return Decision(key, process, effect, True)

    def start(self, process, start):
        """Starts a process, unless it has started, and says how it did."""
        self._run("INSERT INTO vow_processes VALUES (?, ?, ?) ON CONFLICT DO NOTHING", (self.core.name, process, start))
        return self.started(process)

    def started(self, process):
        """How this process started, or None if it hasn't."""
        row = self._run("SELECT start FROM vow_processes WHERE core = ? AND name = ?", (self.core.name, process)).fetchone()
        return row and row[0]

    def _started(self, process, start):
        if start is not None:
            self._run("INSERT INTO vow_processes VALUES (?, ?, ?) ON CONFLICT DO NOTHING", (self.core.name, process, start))
        self._lock(process)
        known = self.started(process)
        if known is None:
            raise ValueError(f"{process} hasn't started")
        if start is not None and known != start:
            raise ValueError(f"{process} started as {known!r}, and not as {start!r}")
        return known

    def _decide(self, process, start, command):
        rows = self._run(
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
        """Call this just before performing an effect, and perform it only if the answer is yes.

        It is no if the effect was called off or is done, and, without `redo`, if anybody has begun it before.
        """
        change = self._run(
            "UPDATE vow_commands SET outcome = 'begun' WHERE key = ? AND outcome IN ('open', ?)",
            (decision.key, "begun" if self.redo else "open"),
        )
        return change.rowcount == 1

    def finish(self, decision, outcome="done"):
        """Notes that the effect was performed, or how else it ended. What was overtaken stays so for a person to see."""
        self._run(
            "UPDATE vow_commands SET outcome = CASE WHEN outcome LIKE 'overtaken%' THEN 'overtaken, ' || ? ELSE ? END WHERE key = ?",
            (outcome, outcome, decision.key),
        )

    def undone(self, process=None):
        """What may not have been performed, oldest first. With `redo`, perform it. Without, a person has to look, unless
        a worker is still at it."""
        known = self.redo or self.performs is not None
        return self._with("outcome IN ('open', 'begun')" if known else "outcome = 'begun'", process)

    def overtaken(self, process=None):
        """What was begun before a stop, and may have happened all the same. A person has to look."""
        return self._with("outcome LIKE 'overtaken%'", process)

    def declined(self, process=None):
        return self._with("outcome = 'declined'", process)

    def _with(self, condition, process):
        mine, values = "core = ?", (self.core.name,)
        if process is not None:
            mine, values = "core = ? AND process = ?", (self.core.name, process)
        rows = self._run(f"SELECT key, process, effect FROM vow_commands WHERE {mine} AND {condition} ORDER BY id", values)
        return [Decision(key, name, _effect(text), False) for key, name, text in rows.fetchall()]

    def age(self, process, effect):
        """How many seconds ago the core last decided on this effect. It is only as good as the clock."""
        (at,) = self._run(
            "SELECT max(at) FROM vow_commands WHERE core = ? AND process = ? AND effect = ?",
            (self.core.name, process, " ".join(map(str, effect))),
        ).fetchone()
        return self.clock() - at


def _effect(text):
    name, *numbers = text.split(" ")
    return (name, *map(int, numbers))
