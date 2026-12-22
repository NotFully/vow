"""Keeps the journal of vow_journal.py in Postgres, for workers on many machines. It needs psycopg 3.

`tell` locks only the job or order at hand, so a slow core holds up nobody else.
"""
import time

from psycopg.pq import TransactionStatus
from psycopg.rows import tuple_row

from vow_journal import Journal


class PostgresJournal(Journal):
    """Like Journal, on a psycopg connection with autocommit. Each thread or program needs a connection of its own.

    The tables are looked for in its search_path, and made in the first schema there if there are none.

    If the connection is lost, nobody knows whether the last call was stored. So its error isn't a no: open a new
    journal and start the host again from its beginning, as after a crash.

    `timeout` is how many seconds `tell` waits for another worker at the same process, and also after how many Postgres
    gives up on a worker that has fallen silent in the middle of it.
    """

    def __init__(self, connection, core, redo, timeout=30, clock=time.time, performs=None):
        if not connection.autocommit:
            # Otherwise a yes from `begin` would be taken back if the worker dies, and the effect repeated.
            raise ValueError("the journal needs a connection with autocommit=True")
        self.core, self.redo, self.clock, self.performs = core, redo, clock, performs
        self.db, self.timeout = connection, f"{int(timeout * 1000)}ms"
        if self._run("SHOW synchronous_commit").fetchone() == ("off",):
            raise ValueError("with synchronous_commit = off, Postgres may forget a decision after the money has left")
        if not self._exists():
            self._in_transaction(self._prepare)
        self._check_version()

    def _exists(self):
        # `to_regclass` may not see yet what another worker has just made.
        found = "SELECT 1 FROM pg_tables WHERE tablename = 'vow_version' AND schemaname = ANY (current_schemas(false))"
        return self._run(found).fetchone() is not None

    def _prepare(self):
        self._run("SELECT pg_advisory_xact_lock(hashtext('vow_version'))")
        if not self._exists():  # another worker may have been faster
            self._create("BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY")

    def _run(self, query, values=()):
        return self.db.cursor(row_factory=tuple_row).execute(query.replace("%", "%%").replace("?", "%s"), values)

    def _lock(self, process):
        self._run("SELECT 1 FROM vow_processes WHERE core = ? AND name = ? FOR UPDATE", (self.core.name, process))

    def _in_transaction(self, action):
        if self.db.info.transaction_status != TransactionStatus.IDLE:
            raise ValueError("the connection is in a transaction of somebody else")
        try:
            # What others have committed has to be seen once the lock is ours, and a stricter level wouldn't show it.
            self._run("BEGIN ISOLATION LEVEL READ COMMITTED READ WRITE")
            limits = "SELECT set_config('lock_timeout', ?, true), set_config('idle_in_transaction_session_timeout', ?, true)"
            self._run(limits, (self.timeout, self.timeout))
            result = action()
            self._run("COMMIT")
            return result
        except BaseException:
            try:
                if self.db.info.transaction_status != TransactionStatus.IDLE:
                    self._run("ROLLBACK")
            except Exception:
                self.db.close()  # and Postgres rolls back
            raise
