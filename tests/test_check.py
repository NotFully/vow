#!/usr/bin/env python3
"""The checker has to find each of these bugs, and to say nothing about the code that is right."""
import ast
import asyncio
import functools
import itertools
import os
import re
import sqlite3
import sys
import threading
import time
import warnings
from pathlib import Path
from types import SimpleNamespace

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))
from vow_check import checks, explore  # noqa: E402
from vow_check import (  # noqa: E402
    Broken, TooFewRuns, WorkFailed, check_agent, check_approval, check_booking, check_handler, check_job, check_limit,
    check_order, check_refund, check_rule, check_subscription, proved,
)

ME = [sys.modules[__name__]]
SECONDS = 10 if sys.platform == "darwin" else 4  # the Macs of GitHub are slow to start processes


def database(world, *statements, timeout=5):
    def connect():
        return sqlite3.connect(world.folder / "test.db", isolation_level=None, timeout=timeout)

    db = connect()
    for statement in statements:
        db.execute(statement)
    db.close()
    return connect


JOBS = "CREATE TABLE jobs (holder TEXT, until REAL, done INTEGER)", "INSERT INTO jobs VALUES (NULL, 0, 0)"


# Wrong


def nothing_at_all(world):
    return lambda message, work: work()


def marked_after(world):
    seen = set()

    def deliver(message, work):
        if "job" in seen:
            return
        work()
        seen.add("job")

    return deliver


def marked_before(world):
    """Looks safe, but two workers can pass the check before either has marked it."""
    seen = set()

    def deliver(message, work):
        if "job" in seen:
            return
        seen.add("job")
        work()

    return deliver


def by_message_id(world):
    """Tells messages apart, and here two messages are about the same job."""
    seen, lock = set(), threading.Lock()

    def deliver(message, work):
        with lock:
            if message.id in seen:
                return
            seen.add(message.id)
        work()

    return deliver


def lease(world, holder, seconds=3600):
    connect = database(world, *JOBS)

    def deliver(message, work):
        db, now, me = connect(), world.clock(), holder(message)
        taken = db.execute(
            "UPDATE jobs SET holder = ?, until = ? WHERE done = 0 AND (until <= ? OR holder = ?)", (me, now + seconds, now, me)
        ).rowcount
        if not taken:
            return
        work()
        db.execute("UPDATE jobs SET done = 1")

    return deliver


def lease_forgets(world):
    """The lease is right, but nobody notes that the job is done."""
    connect = database(world, *JOBS)

    def deliver(message, work):
        now = world.clock()
        if connect().execute("UPDATE jobs SET until = ? WHERE until <= ?", (now + 3600, now)).rowcount:
            work()

    return deliver


def never_again(world):
    """At most once, so a crash loses the job."""
    connect = database(world, *JOBS)

    def deliver(message, work):
        if connect().execute("UPDATE jobs SET done = 1 WHERE done = 0").rowcount:
            work()

    return deliver


def async_race(world):
    seen = set()

    async def deliver(message, work):
        if "job" not in seen:
            await asyncio.sleep(0)
            seen.add("job")
            await work()

    return deliver


def counted_apart(world, limit):
    left = [limit]

    def take():
        if left[0] > 0:
            left[0] -= 1
            return True
        return False

    return take


def one_too_many(world, limit):
    connect = database(world, "CREATE TABLE stock (n INTEGER)", f"INSERT INTO stock VALUES ({limit})")
    return lambda: connect().execute("UPDATE stock SET n = n - 1 WHERE n >= 0").rowcount


def returned_twice(world, limit):
    connect = database(world, "CREATE TABLE stock (n INTEGER)", f"INSERT INTO stock VALUES ({limit})")
    take = lambda: connect().execute("UPDATE stock SET n = n - 1 WHERE n > 0").rowcount  # noqa: E731
    return take, lambda: connect().execute("UPDATE stock SET n = n + 2")


REFUNDS = (
    "CREATE TABLE payment (paid INTEGER, back INTEGER)", "CREATE TABLE refunds (id TEXT PRIMARY KEY, stage TEXT)",
)


def refunds(world, paid):
    return database(world, *REFUNDS, f"INSERT INTO payment VALUES ({paid}, 0)")


def refund_marked_after(world, paid):
    connect = refunds(world, paid)

    def refund(request, send):
        db = connect()
        if db.execute("SELECT 1 FROM refunds WHERE id = ?", (request.id,)).fetchone():
            return
        if db.execute("UPDATE payment SET back = back + ? WHERE back + ? <= paid", (request.amount, request.amount)).rowcount:
            send(request.amount)
            db.execute("INSERT OR IGNORE INTO refunds VALUES (?, 'done')", (request.id,))

    return refund


def refund_asked_again(world, paid):
    """The bank said nothing, and this takes that for a no."""
    connect = refunds(world, paid)

    def refund(request, send):
        if not reserve(connect(), request):
            return
        for _ in range(3):
            try:
                return send(request.amount)
            except TimeoutError:
                pass

    return refund


def refund_over_the_total(world, paid):
    """Each request has a key, but two of them read the same total."""
    connect = refunds(world, paid)

    def refund(request, send):
        db = connect()
        total, back = db.execute("SELECT * FROM payment").fetchone()
        if back + request.amount <= total:
            send(request.amount, key=request.id)
            db.execute("UPDATE payment SET back = back + ?", (request.amount,))

    return refund


def reserve(db, request):
    """Notes the request and counts its money, both or neither. Says whether it is a new one."""
    db.execute("BEGIN IMMEDIATE")
    try:
        new = db.execute("INSERT OR IGNORE INTO refunds VALUES (?, 'asked')", (request.id,)).rowcount and db.execute(
            "UPDATE payment SET back = back + ? WHERE back + ? <= paid", (request.amount, request.amount)
        ).rowcount
        db.execute("COMMIT" if new else "ROLLBACK")
        return new
    except BaseException:
        db.execute("ROLLBACK")
        raise


def book_if_free(world):
    connect = database(world, "CREATE TABLE seat (who TEXT)", "INSERT INTO seat VALUES (NULL)")

    def book(who):
        db = connect()
        if db.execute("SELECT who FROM seat").fetchone()[0] in (None, who):
            db.execute("UPDATE seat SET who = ?", (who,))
            return True

    return book


SEAT = "CREATE TABLE seat (who TEXT, until REAL, booked INTEGER)", "INSERT INTO seat VALUES (NULL, 0, 0)"


def seats(world, confirming, cancelling="who = ?"):
    connect = database(world, *SEAT)

    def hold(who):
        now = world.clock()
        return connect().execute(
            "UPDATE seat SET who = ?, until = ? WHERE booked = 0 AND (until <= ? OR who = ?)", (who, now + 600, now, who)
        ).rowcount

    def confirm(who):
        return confirming(connect(), who, world.clock())

    def cancel(who):
        connect().execute(f"UPDATE seat SET who = NULL, until = 0, booked = 0 WHERE {cancelling}", (who,))

    return hold, confirm, cancel


def confirm_blindly(db, who, now):
    """Its hold may have ended, and somebody else may have the seat."""
    return db.execute("UPDATE seat SET who = ?, booked = 1 WHERE booked = 0", (who,)).rowcount


def confirm_in_two_steps(db, who, now):
    if db.execute("SELECT 1 FROM seat WHERE who = ? AND until > ?", (who, now)).fetchone():
        db.execute("UPDATE seat SET who = ?, booked = 1", (who,))
        return True


def transfer(world, together):
    connect = database(world, "CREATE TABLE money (who TEXT, n INTEGER)", "INSERT INTO money VALUES ('ann', 100), ('bob', 0)")

    def move(message):
        db = connect()
        if together:
            db.execute("BEGIN IMMEDIATE")
        db.execute("UPDATE money SET n = n - 10 WHERE who = 'ann'")
        db.execute("UPDATE money SET n = n + 10 WHERE who = 'bob'")
        if together:
            db.execute("COMMIT")

    def rule():
        total = connect().execute("SELECT sum(n) FROM money").fetchone()[0]
        assert total == 100, f"there is {total} in all"

    return move, rule


def counted_twice(world):
    """A message that comes again counts again, and no crash is needed for it."""
    seen, total = set(), []

    def count(message):
        seen.add(message.id)
        total.append(1)

    return [count], lambda: len(seen) == len(total)


# Right


def refund_with_a_key(world, paid):
    """Money is counted before it goes, and the key lets everybody ask the bank again."""
    connect = refunds(world, paid)

    def refund(request, send):
        db = connect()
        if reserve(db, request) or db.execute("SELECT 1 FROM refunds WHERE id = ? AND stage = 'asked'", (request.id,)).fetchone():
            send(request.amount, key=request.id)
            db.execute("UPDATE refunds SET stage = 'done' WHERE id = ?", (request.id,))

    return refund


def refund_given_up(world, paid):
    """When the bank refuses, no money went, so the reservation goes back."""
    lock, kept, done = threading.Lock(), {}, set()

    def refund(request, send):
        with lock:
            if request.id in done or request.id not in kept and sum(kept.values()) + request.amount > paid:
                return
            kept[request.id] = request.amount
            while request.id not in done:
                try:
                    send(request.amount, key=request.id)
                    done.add(request.id)
                except TimeoutError:
                    pass
                except WorkFailed:
                    del kept[request.id]
                    return

    return refund


def refund_at_most_once(world, paid):
    connect = refunds(world, paid)

    def refund(request, send):
        if reserve(connect(), request):
            send(request.amount)

    return refund


def refund_async(world, paid):
    plain = refund_with_a_key(world, paid)

    async def refund(request, send):
        later = []
        plain(request, lambda amount, key: later.append((amount, key)))
        for amount, key in later:
            await send(amount, key=key)

    return refund


def book_at_once(world):
    connect = database(world, "CREATE TABLE seat (who TEXT)", "INSERT INTO seat VALUES (NULL)")
    return (
        lambda who: connect().execute("UPDATE seat SET who = ? WHERE who IS NULL OR who = ?", (who, who)).rowcount,
        lambda who: connect().execute("UPDATE seat SET who = NULL WHERE who = ?", (who,)),
    )


def hold_keeps_its_end(world):
    """Asking again is answered with yes, and the hold ends when it would have ended."""
    hold, confirm, cancel = seats(world, confirm_at_once)
    connect = lambda: sqlite3.connect(world.folder / "test.db", isolation_level=None)  # noqa: E731

    def hold_once(who):
        if connect().execute("SELECT 1 FROM seat WHERE who = ? AND booked = 0 AND until > ?", (who, world.clock())).fetchone():
            return True
        return connect().execute(
            "UPDATE seat SET who = ?, until = ? WHERE booked = 0 AND until <= ?", (who, world.clock() + 600, world.clock())
        ).rowcount

    return hold_once, confirm, cancel


def confirm_at_once(db, who, now):
    return db.execute("UPDATE seat SET booked = 1 WHERE who = ? AND (booked = 1 OR until > ?)", (who, now)).rowcount


def confirm_late(db, who, now):
    """The hold is over, but nobody else has taken the seat. That is fine."""
    return db.execute("UPDATE seat SET booked = 1 WHERE who = ?", (who,)).rowcount


def by_delivery(world):
    return lease(world, lambda message: message.delivery)


def under_a_lock(world):
    """The second worker waits for the lock while the first is at work."""
    lock, done = threading.Lock(), []

    def deliver(message, work):
        with lock:
            if not done:
                work()
                done.append(True)

    return deliver


def in_a_transaction(world):
    """Another worker waits in SQLite, and gives up soon."""
    connect = database(world, *JOBS, timeout=0.02)

    def deliver(message, work):
        db = connect()
        db.execute("BEGIN IMMEDIATE")
        try:
            if db.execute("SELECT done FROM jobs").fetchone() == (0,):
                work()
                db.execute("UPDATE jobs SET done = 1")
            db.execute("COMMIT")
        except BaseException:
            db.execute("ROLLBACK")
            raise

    return deliver


def lock_by_hand(world):
    lock, done = threading.Lock(), []

    def deliver(message, work):
        lock.acquire()
        try:
            if not done:
                work()
                done.append(True)
        finally:
            lock.release()

    return deliver


def three_tries(world):
    connect = database(world, "CREATE TABLE jobs (tries INTEGER, busy INTEGER, done INTEGER)", "INSERT INTO jobs VALUES (0, 0, 0)")

    def deliver(message, work):
        db = connect()
        if not db.execute("UPDATE jobs SET tries = tries + 1, busy = 1 WHERE tries < 3 AND busy = 0 AND done = 0").rowcount:
            return
        try:
            work()
        except WorkFailed:
            db.execute("UPDATE jobs SET busy = 0")
            return
        db.execute("UPDATE jobs SET done = 1")

    return deliver


def fake_in_a_global(world):
    """The code under test finds the work in a global, where each delivery puts its own."""
    global WORK
    lock, done = threading.Lock(), []

    def deliver(message, work):
        global WORK
        WORK = work
        with lock:
            if not done:
                WORK()
                done.append(True)

    return deliver


def async_right(world):
    connect = database(world, *JOBS)

    async def deliver(message, work):
        now = world.clock()
        if connect().execute("UPDATE jobs SET until = ? WHERE done = 0 AND until <= ?", (now + 60, now)).rowcount:
            await asyncio.sleep(0)
            await work()
            connect().execute("UPDATE jobs SET done = 1")

    return deliver


def counted_together(world, limit):
    connect = database(world, "CREATE TABLE stock (n INTEGER)", f"INSERT INTO stock VALUES ({limit})")
    take = lambda: connect().execute("UPDATE stock SET n = n - 1 WHERE n > 0").rowcount  # noqa: E731
    return take, lambda: connect().execute("UPDATE stock SET n = n + 1")


TWICE, AGAIN, OFTEN = "twice at once", "again after the job was done", "more often than the limit"
# Handlers, with no rule at all


def account(world, *more, timeout=5):
    connect = database(world, "CREATE TABLE account (balance INT, bonus INT)", "INSERT INTO account VALUES (100, 0)",
                       "CREATE TABLE seen (id TEXT PRIMARY KEY, until REAL, done INT)", *more, timeout=timeout)

    def state():
        db = connect()
        return db.execute("SELECT * FROM account").fetchall()

    return connect, state


def adds_each_time(world):
    connect, state = account(world)

    def paid(message):
        connect().execute("UPDATE account SET balance = balance + 10")

    return paid, state


def adds_in_two_steps(world):
    connect, state = account(world)

    def paid(message):
        db = connect()
        if db.execute("SELECT 1 FROM seen WHERE id = ?", (message.id,)).fetchone():
            return
        db.execute("UPDATE account SET balance = balance + 10")
        db.execute("INSERT OR IGNORE INTO seen VALUES (?, 0, 1)", (message.id,))

    return paid, state


def claims_and_forgets(world):
    connect, state = account(world)

    def paid(message):
        db = connect()
        if db.execute("INSERT OR IGNORE INTO seen VALUES (?, 0, 0)", (message.id,)).rowcount:
            db.execute("UPDATE account SET balance = balance + 10")

    return paid, state


def reads_then_writes(world):
    connect, state = account(world)

    async def paid(message):
        db = connect()
        (balance,), = db.execute("SELECT balance FROM account").fetchall()
        db.execute("UPDATE account SET balance = ?", (balance + 10,))

    return paid, state


def spends_what_is_gone(world):
    connect, state = account(world)

    def buy(message):
        db = connect()
        if db.execute("SELECT balance FROM account").fetchone()[0] < 60:
            return False
        db.execute("UPDATE account SET balance = balance - 60")

    def bonus(message):
        connect().execute("UPDATE account SET bonus = bonus + 1")

    return [buy, bonus], state


def half_a_request(world):
    connect, state = account(world)

    def request(message):
        db = connect()
        db.execute("UPDATE account SET balance = balance - 10")
        db.execute("UPDATE account SET bonus = bonus + 10")

    return request, state


def with_an_inbox(world):
    connect, state = account(world)

    def once(change):
        def handle(message):
            db = connect()
            db.execute("BEGIN IMMEDIATE")
            try:
                if db.execute("INSERT OR IGNORE INTO seen VALUES (?, 0, 1)", (message.id,)).rowcount:
                    change(db)
                db.execute("COMMIT")
            except BaseException:
                db.execute("ROLLBACK")
                raise

        return handle

    def buy(db):
        if not db.execute("UPDATE account SET balance = balance - 60 WHERE balance >= 60").rowcount:
            raise ValueError("not enough money")

    def refill(db):
        db.execute("UPDATE account SET balance = balance + 25")

    return [once(buy), once(refill)], state


def sets_a_value(world):
    connect, state = account(world)

    async def handle(message):
        db = connect()
        db.execute("UPDATE account SET balance = ?", (int(message.id[-1]),))

    return handle, state


def in_one_query(world):
    connect, state = account(world)

    def buy(message):
        return bool(connect().execute("UPDATE account SET balance = balance - 60, bonus = bonus + 1 WHERE balance >= 60").rowcount)

    return buy, state


def by_version(world):
    """Reads, and writes only if nobody else has in the meantime. Says so with an error otherwise."""
    connect, state = account(world)

    def add(message):
        db = connect()
        balance, bonus = db.execute("SELECT * FROM account").fetchone()
        if not db.execute("UPDATE account SET balance = ?, bonus = ? WHERE bonus = ?", (balance + 10, bonus + 1, bonus)).rowcount:
            raise RuntimeError("somebody else was faster")

    return add, state


def expires(world):
    """What time does to the state in a calm run too is no bug."""
    connect, _ = account(world)

    def hold(message):
        connect().execute("INSERT OR IGNORE INTO seen VALUES (?, ?, 0)", (message.id, world.clock() + 900))

    def state():
        return sorted(row[0] for row in connect().execute("SELECT id FROM seen WHERE until > ?", (world.clock(),)))

    return hold, state


def reminds_and_expires(world):
    """What happens depends on how much time has passed, and there are two limits."""
    connect, _ = account(world)

    def place(message):
        connect().execute("INSERT OR IGNORE INTO seen VALUES (?, ?, 0)", (message.id, world.clock()))

    def sweep(message):
        now = world.clock()
        connect().execute("UPDATE seen SET done = CASE WHEN until <= ? THEN 2 WHEN until <= ? THEN max(done, 1) ELSE done END",
                          (now - 6 * 3600, now - 7200))

    return [place, sweep], lambda: connect().execute("SELECT id, done FROM seen ORDER BY id").fetchall()


def waits_for_a_long_lease(world):
    """The second kind of message fails until the first is done, and that one may be held up for five hours."""
    connect, _ = account(world)

    def order(message):
        db, now = connect(), world.clock()
        if not db.execute("INSERT INTO seen VALUES ('order', ?, 0) ON CONFLICT (id) DO UPDATE SET until = excluded.until"
                          " WHERE until <= ?", (now + 5 * 3600, now)).rowcount:
            return db.execute("SELECT done FROM seen WHERE id = 'order'").fetchone() == (1,)
        db.execute("UPDATE seen SET done = 1 WHERE id = 'order'")

    def item(message):
        db = connect()
        if db.execute("SELECT done FROM seen WHERE id = 'order'").fetchone() != (1,):
            raise LookupError("no order yet")
        db.execute("INSERT OR IGNORE INTO seen VALUES (?, 0, 1)", (message.id,))

    return [order, item], lambda: connect().execute("SELECT id, done FROM seen ORDER BY id").fetchall()


LIBRARY = {}  # its file isn't one that the checker watches
exec(compile("""
def mark_and_pay(db, id):
    db.execute("INSERT INTO seen VALUES (?, 0, 1)", (id,))
    db.execute("UPDATE account SET balance = balance + 10")
""", "<library>", "exec"), LIBRARY)


def dies_in_a_library(world):
    connect, _ = account(world)

    def handle(message):
        db = connect()
        if not db.execute("SELECT 1 FROM seen WHERE id = ?", (message.id,)).fetchone():
            LIBRARY["mark_and_pay"](db, message.id)

    def state():
        db = connect()
        db.row_factory = sqlite3.Row
        return db.execute("SELECT * FROM account").fetchall()

    return handle, state


def never_ends(world):
    def handle(message):
        while True:
            world.sleep(1)

    return handle, account(world)[1]


def under_a_lock_of_one_process(world):
    """Right as long as there is one process."""
    connect, state = account(world)
    lock = threading.Lock()

    def paid(message):
        with lock:
            db = connect()
            (balance,), = db.execute("SELECT balance FROM account").fetchall()
            db.execute("UPDATE account SET balance = ?", (balance + 10,))

    return paid, state


exec(compile("""
import contextlib, os

@contextlib.contextmanager
def lock_file(path):
    os.close(os.open(path, os.O_CREAT | os.O_EXCL))
    try:
        yield
    finally:
        os.remove(path)
""", "/usr/lib/lock_file.py", "exec"), LIBRARY)


def under_a_lock_file(world):
    """Right as long as nobody pulls the plug: then the file stays, and nobody gets in any more."""
    connect, state = account(world)

    def paid(message):
        with LIBRARY["lock_file"](world.folder / "busy"):
            db = connect()
            if not db.execute("SELECT 1 FROM seen WHERE id = ?", (message.id,)).fetchone():
                db.execute("BEGIN")
                db.execute("INSERT INTO seen VALUES (?, 0, 1)", (message.id,))
                db.execute("UPDATE account SET balance = balance + 10")
                db.execute("COMMIT")

    return paid, state


def under_a_lock_on_a_file(world):
    """The system frees such a lock when its process dies."""
    path, busy = world.folder / "balance", world.folder / "busy"
    path.write_text("100")

    def paid(message):
        import fcntl

        with open(busy, "w") as file:
            fcntl.lockf(file, fcntl.LOCK_EX)
            balance = int(path.read_text())
            new = path.with_suffix(".new")
            new.write_text(str(balance + 10))
            os.replace(new, path)

    return paid, lambda: path.read_text()


def exits_by_itself(world):
    return (lambda message: os._exit(3)), lambda: 1


def tells_the_time(world):
    connect, _ = account(world)

    def hold(message):
        connect().execute("INSERT OR IGNORE INTO seen VALUES (?, ?, 0)", (message.id, world.clock()))

    return hold, lambda: connect().execute("SELECT * FROM seen").fetchall()


# Approvals


def asking(world):
    """One question for a message, and its state."""
    connect = database(world, "CREATE TABLE questions (id TEXT PRIMARY KEY, state TEXT)")

    def run(message, ask, act):
        db = connect()
        db.execute("INSERT OR IGNORE INTO questions VALUES (?, 'asked')", (message.id,))
        [(state,)] = db.execute("SELECT state FROM questions WHERE id = ?", (message.id,))
        db.close()
        if state == "asked":
            ask(message.id)

    def move(question, old, new):
        db = connect()
        moved = db.execute("UPDATE questions SET state = ? WHERE id = ? AND state = ?", (new, question, old)).rowcount
        db.close()
        return moved == 1

    return connect, run, move


def yes_claims(world):
    connect, run, move = asking(world)

    def approve(question, act):
        if move(question, "asked", "doing"):
            try:
                act(question)
            except WorkFailed:
                move(question, "doing", "asked")
            else:
                move(question, "doing", "done")

    return run, approve, lambda question: move(question, "asked", "off")


def yes_is_kept(world):
    """The yes is only written down, and whoever gets the message again does it, with a key."""
    connect, first, move = asking(world)

    def run(message, ask, act):
        first(message, ask, act)
        db = connect()
        [(state,)] = db.execute("SELECT state FROM questions WHERE id = ?", (message.id,))
        db.close()
        if state == "doing" or move(message.id, "yes", "doing"):
            act(message.id, key=message.id)
            move(message.id, "doing", "done")

    def revoke(question):
        return move(question, "asked", "off") or move(question, "yes", "off")

    return run, lambda question, act: move(question, "asked", "yes"), revoke


def yes_async(world):
    left = {}  # a question may be taken once, by the yes or by the one who calls it off

    async def run(message, ask, act):
        if left.setdefault(message.id, {"it": True}):
            await ask(message.id)

    async def approve(question, act):
        if left[question].pop("it", False):
            await act(question)

    async def revoke(question):
        return left[question].pop("it", False)

    return run, approve, revoke


def asked_once_is_enough(world):
    asked = set()

    def run(message, ask, act):
        if message.id in asked:
            act(message.id)
        else:
            asked.add(message.id)
            ask(message.id)

    return run, lambda question, act: None


def does_not_ask(world):
    return lambda message, ask, act: act(message.id), lambda question, act: None


def yes_read_then_done(world):
    connect, run, move = asking(world)

    def approve(question, act):
        db = connect()
        [(state,)] = db.execute("SELECT state FROM questions WHERE id = ?", (question,))
        db.close()
        if state == "asked":
            act(question)
            move(question, "asked", "done")

    return run, approve


def yes_for_good(world):
    connect, first, move = asking(world)

    def run(message, ask, act):
        first(message, ask, act)
        if move(message.id, "yes", "yes"):
            act(message.id)

    return run, lambda question, act: move(question, "asked", "yes")


def yes_to_the_latest(world):
    latest, done = [], set()

    def run(message, ask, act):
        latest.append(message.id)
        ask(message.id)

    def approve(question, act):
        wanted = latest[-1]
        if wanted not in done:
            done.add(wanted)
            act(wanted)

    return run, approve


def yes_tried_again(world):
    connect, run, move = asking(world)

    def approve(question, act):
        if move(question, "asked", "doing"):
            try:
                act(question)
            except TimeoutError:
                act(question)

    return run, approve


def called_off_too_late(world):
    run, approve, revoke = yes_claims(world)
    return run, approve, lambda question: True


# Subscriptions


def subscribed(world, claim="INSERT OR IGNORE INTO charged SELECT ?, 'doing' WHERE (SELECT active FROM sub)"):
    """Whoever writes the period down first may charge for it."""
    connect = database(
        world, "CREATE TABLE sub (active INTEGER)", "INSERT INTO sub VALUES (1)",
        "CREATE TABLE charged (period INTEGER PRIMARY KEY, state TEXT)")

    def run(statement, *values):
        db = connect()
        cursor = db.execute(statement, values)
        rows, changed = cursor.fetchall(), cursor.rowcount
        db.close()
        return rows if cursor.description else changed == 1

    def due(period, charge):
        if run(claim, period):
            try:
                charge(period)
            except WorkFailed:
                run("DELETE FROM charged WHERE period = ?", period)

    return run, due, lambda: run("UPDATE sub SET active = 0"), lambda: run("UPDATE sub SET active = 1")


def period_claims(world):
    return subscribed(world)[1:]


def period_is_the_key(world):
    run, _, cancel, resume = subscribed(world)

    def due(period, charge):
        [(active, done)] = run("SELECT active, (SELECT count(*) FROM charged WHERE period = ?) FROM sub", period)
        if active and not done:
            charge(period, key=f"period-{period}")
            run("INSERT OR IGNORE INTO charged VALUES (?, 'done')", period)

    return due, cancel, resume


def period_async(world):
    left, active = {}, [True]

    async def due(period, charge):
        if active[0] and left.setdefault(period, {"it": True}).pop("it", False):
            await charge(period)

    async def cancel():
        active[0] = False

    async def resume():
        active[0] = True

    return due, cancel, resume


def never_cancelled(world):
    return subscribed(world, "INSERT OR IGNORE INTO charged VALUES (?, 'doing')")[1:]


def period_marked_after(world):
    run, _, cancel, _ = subscribed(world)

    def due(period, charge):
        if not run("SELECT 1 FROM charged WHERE period = ?", period):
            charge(period)
            run("INSERT INTO charged VALUES (?, 'done')", period)

    return due


def only_the_last_period(world):
    """Knows only the period that it charged last, so one that comes late makes it forget."""
    last, lock = [None], threading.Lock()

    def due(period, charge):
        with lock:
            new, last[0] = last[0] != period, period
        if new:
            charge(period)

    return due


def resumed_from_scratch(world):
    run, due, cancel, _ = subscribed(world)

    def resume():
        run("DELETE FROM charged")
        run("UPDATE sub SET active = 1")

    return due, cancel, resume


def taken_up_after_the_end(world):
    """Finishes what a dead worker began, and doesn't look whether it was cancelled since."""
    run, _, cancel, resume = subscribed(world)

    def due(period, charge):
        run("INSERT OR IGNORE INTO charged SELECT ?, 'doing' WHERE (SELECT active FROM sub)", period)
        if run("SELECT 1 FROM charged WHERE period = ? AND state = 'doing'", period):
            charge(period, key=period)
            run("UPDATE charged SET state = 'done' WHERE period = ?", period)

    return due, cancel, resume


# Orders


def ordered(world, due, claim="UPDATE orders SET state = 'paid' WHERE state = 'open' AND ? = ?"):
    """Whoever writes down first that it is paid may issue it."""
    connect = database(
        world, "CREATE TABLE orders (state TEXT)", "INSERT INTO orders VALUES ('open')",
        "CREATE TABLE back (id TEXT PRIMARY KEY, amount INTEGER)")

    def run(statement, *values):
        db = connect()
        cursor = db.execute(statement, values)
        rows, changed = cursor.fetchall(), cursor.rowcount
        db.close()
        return rows if cursor.description else changed == 1

    def pay(payment, issue):
        if run(claim, payment.amount, due):
            try:
                issue()
            except WorkFailed:
                run("UPDATE orders SET state = 'open'")

    return run, pay, lambda: run("UPDATE orders SET state = 'cancelled' WHERE state = 'open'")


def order_claims(world, due):
    return ordered(world, due)[1:]


def order_is_the_key(world, due):
    run, _, cancel = ordered(world, due)

    def pay(payment, issue):
        if payment.amount == due:
            run("UPDATE orders SET state = 'paid' WHERE state = 'open'")
            if run("SELECT 1 FROM orders WHERE state = 'paid'"):
                issue(key="order")
                run("UPDATE orders SET state = 'issued'")

    def refund(request, send):
        if run("INSERT OR IGNORE INTO back SELECT ?1, ?2 WHERE (SELECT state FROM orders) IN ('paid', 'issued') "
               "AND (SELECT coalesce(sum(amount), 0) FROM back) + ?2 <= ?3", request.id, request.amount, due):
            send(request.amount)

    return pay, cancel, refund


def order_async(world, due):
    left = [True]

    async def pay(payment, issue):
        if payment.amount == due and left and left.pop():
            await issue()

    async def cancel():
        return bool(left and left.pop())

    return pay, cancel


def order_marked_after(world, due):
    run, _, _ = ordered(world, due)

    def pay(payment, issue):
        if payment.amount == due and run("SELECT 1 FROM orders WHERE state = 'open'"):
            issue()
            run("UPDATE orders SET state = 'issued'")

    return pay


def order_told_apart_by_payment(world, due):
    run, _, _ = ordered(world, due)

    def pay(payment, issue):
        if payment.amount == due and run("INSERT OR IGNORE INTO back VALUES (?, 0)", payment.id):
            issue()

    return pay


def order_for_any_amount(world, due):
    return ordered(world, due, "UPDATE orders SET state = 'paid' WHERE state = 'open' AND ? <= ?")[1]


def order_never_cancelled(world, due):
    return ordered(world, due, "UPDATE orders SET state = 'paid' WHERE state != 'paid' AND ? = ?")[1:]


def order_cancelled_in_two_steps(world, due):
    run, pay, _ = ordered(world, due)

    def cancel():
        [(state,)] = run("SELECT state FROM orders")
        if state == "paid":
            return False
        return run("UPDATE orders SET state = 'cancelled'")

    return pay, cancel


def order_forgets_that_it_was_issued(world, due):
    """A refund changes the state, and then the bank tells of the same payment again."""
    run, pay, _ = ordered(world, due, "UPDATE orders SET state = 'paid' WHERE state != 'paid' AND ? = ?")

    def refund(request, send):
        if run("UPDATE orders SET state = 'refunded' WHERE state = 'paid'"):
            send(request.amount)

    return pay, None, refund


def order_paid_back_unpaid(world, due):
    run, pay, cancel = ordered(world, due)

    def refund(request, send):
        if run("INSERT OR IGNORE INTO back SELECT ?1, ?2 WHERE (SELECT coalesce(sum(amount), 0) FROM back) + ?2 <= ?3",
               request.id, request.amount, due):
            send(request.amount)

    return pay, cancel, refund


def order_paid_back_twice(world, due):
    run, pay, cancel = ordered(world, due)

    def refund(request, send):
        if run("SELECT 1 FROM orders WHERE state = 'paid'") and run("INSERT OR IGNORE INTO back VALUES (?, 0)", request.id):
            send(request.amount)

    return pay, cancel, refund


# Agents


def guarded(world, budget, reserve="UPDATE guard SET left = left - :cost WHERE NOT stopped AND left >= :cost", once=True):
    """Takes the cost from the budget first, and gives it back if nothing was done."""
    connect = database(
        world, "CREATE TABLE guard (left INTEGER, stopped INTEGER)", f"INSERT INTO guard VALUES ({budget}, 0)",
        "CREATE TABLE questions (id TEXT PRIMARY KEY, cost INTEGER, state TEXT)")

    def run(statement, **values):
        db = connect()
        cursor = db.execute(statement, values)
        rows, changed = cursor.fetchall(), cursor.rowcount
        db.close()
        return rows if cursor.description else changed == 1

    def pays(name, cost, do):
        """Whether it was done, or may have been."""
        if not run(reserve, cost=cost):
            return False
        try:
            do(name)
        except WorkFailed:
            run("UPDATE guard SET left = left + :cost", cost=cost)
            return False
        except TimeoutError:
            pass
        return True

    def call(wanted, ask, do):
        if not wanted.dangerous:
            return pays(wanted.id, wanted.cost, do)
        run("INSERT OR IGNORE INTO questions VALUES (:id, :cost, 'asked')", id=wanted.id, cost=wanted.cost)
        if run("SELECT 1 FROM questions WHERE id = :id AND state = 'asked'", id=wanted.id):
            ask(wanted.id)

    def approve(question, do):
        if run("UPDATE questions SET state = 'doing' WHERE id = :id AND state = 'asked'", id=question) or not once:
            [(cost,)] = run("SELECT cost FROM questions WHERE id = :id", id=question)
            if not pays(question, cost, do):
                run("UPDATE questions SET state = 'asked' WHERE id = :id", id=question)

    return run, call, approve, lambda: run("UPDATE guard SET stopped = 1")


def agent_reserves(world, budget):
    return guarded(world, budget)[1:]


def agent_with_keys(world, budget):
    """Takes the cost once for each call, and names the call to the tool, which then does it once."""
    run, _, _, stop = guarded(world, budget)

    def call(wanted, ask, do):
        run("INSERT OR IGNORE INTO questions SELECT :id, :cost, 'paid' FROM guard"
            " WHERE left >= :cost + (SELECT coalesce(sum(cost), 0) FROM questions)", id=wanted.id, cost=wanted.cost)
        if run("SELECT 1 FROM questions, guard WHERE id = :id AND NOT stopped", id=wanted.id):
            do(wanted.id, key=wanted.id)

    return call, None, stop


def agent_async(world, budget):
    left, open_questions, lock = [budget], {}, threading.Lock()

    async def pays(name, cost, do):
        with lock:
            enough = left[0] >= cost
            left[0] -= cost * enough
        if enough:
            await do(name)

    async def call(wanted, ask, do):
        if not wanted.dangerous:
            await pays(wanted.id, wanted.cost, do)
        elif open_questions.setdefault(wanted.id, {"cost": wanted.cost}):
            await ask(wanted.id)

    async def approve(question, do):
        cost = open_questions[question].pop("cost", None)
        if cost:
            await pays(question, cost, do)

    async def stop():
        with lock:
            left[0] = 0

    return call, approve, stop


def agent_checks_then_pays(world, budget):
    run, _, _, _ = guarded(world, budget)

    def call(wanted, ask, do):
        [(left,)] = run("SELECT left FROM guard")
        if left >= wanted.cost:
            do(wanted.id)
            run("UPDATE guard SET left = left - :cost", cost=wanted.cost)

    return call


def agent_pays_once(world, budget):
    """Takes the cost once for each call, and does it once more when the call comes again."""
    paid, lock = {}, threading.Lock()

    def call(wanted, ask, do):
        with lock:
            if sum(paid.values()) + wanted.cost <= budget:
                paid[wanted.id] = wanted.cost
        if wanted.id in paid:
            do(wanted.id)

    return call


def agent_cant_be_stopped(world, budget):
    return guarded(world, budget, "UPDATE guard SET left = left - :cost WHERE left >= :cost")[1:]


def agent_is_trusted(world, budget):
    run, call, approve, stop = guarded(world, budget)
    return lambda wanted, ask, do: call(wanted._replace(dangerous=False), ask, do), approve, stop


def agent_clicked_twice(world, budget):
    return guarded(world, budget, once=False)[1:]


def agent_asks_for_the_session(world, budget):
    """Asks each time whether the agent may go on, and the yes counts for what it wants by then."""
    run, first, approve, stop = guarded(world, budget)
    latest = [None]

    def call(wanted, ask, do):
        if wanted.dangerous:
            latest[0] = wanted.id
        first(wanted, lambda question: ask("may it go on?"), do)

    return call, lambda question, do: approve(latest[0], do), stop


CALM = "no calm run gives"
once_each = functools.partial(check_handler, repeats=False)
races_only = functools.partial(check_handler, repeats=False, crashes=False)
real = {"processes": True}

WRONG = [
    ("a handler that adds each time", functools.partial(check_handler, adds_each_time), CALM),
    ("a handler in two steps", functools.partial(check_handler, adds_in_two_steps), CALM),
    ("a handler that claims and forgets", functools.partial(check_handler, claims_and_forgets), CALM),
    ("a handler that dies in a library", functools.partial(check_handler, dies_in_a_library), CALM),
    ("a request that reads, then writes", functools.partial(races_only, reads_then_writes), CALM),
    ("a request that spends what is gone", functools.partial(races_only, spends_what_is_gone), CALM),
    ("half a request", functools.partial(once_each, half_a_request), CALM),
    ("no protection", lambda **o: check_job(nothing_at_all, **o), f"{TWICE}|{AGAIN}"),
    ("marked after the work", lambda **o: check_job(marked_after, **o), TWICE),
    ("marked before the work", lambda **o: check_job(marked_before, **o), f"{TWICE}|{AGAIN}"),
    ("told apart by message", lambda **o: check_job(by_message_id, **o), f"{TWICE}|{AGAIN}"),
    ("a lease for a message", lambda **o: check_job(lambda w: lease(w, lambda m: m.id), **o), TWICE),
    ("a lease that is too short", lambda **o: check_job(by_delivery, work_takes=9000, **o), TWICE),
    ("a lease and no mark", lambda **o: check_job(lease_forgets, **o), AGAIN),
    ("a job that gets lost", lambda **o: check_job(never_again, must_finish=True, **o), "stuck"),
    ("no limit on tries", lambda **o: check_job(by_delivery, limit=2, **o), OFTEN),
    ("an async race", lambda **o: check_job(async_race, **o), TWICE),
    ("a race for the last one", lambda **o: check_limit(counted_apart, 2, **o), "only 2"),
    ("one too many", lambda **o: check_limit(one_too_many, 3, **o), "only 3"),
    ("returned twice", lambda **o: check_limit(returned_twice, 2, **o), "only 2"),
    ("a refund marked after", lambda **o: check_refund(refund_marked_after, **o), "which asked for"),
    ("a refund asked again", lambda **o: check_refund(refund_asked_again, **o), "which asked for"),
    ("refunds over the total", lambda **o: check_refund(refund_over_the_total, **o), "only 100 was paid"),
    ("a seat booked in two steps", lambda **o: check_booking(book_if_free, **o), "while it is"),
    ("a seat confirmed blindly", lambda **o: check_booking(lambda w: seats(w, confirm_blindly), hold_for=600, **o), "while it is"),
    ("a seat confirmed in two steps", lambda **o: check_booking(lambda w: seats(w, confirm_in_two_steps), hold_for=600, **o), "while it is"),
    ("a seat that anybody cancels", lambda **o: check_booking(
        lambda w: seats(w, confirm_at_once, "? != ''"), hold_for=600, **o), "while it is"),
    ("no question", functools.partial(check_approval, does_not_ask), "nobody was asked"),
    ("a question without an answer", functools.partial(check_approval, asked_once_is_enough), "nobody was asked|nobody had said yes"),
    ("two clicks", functools.partial(check_approval, yes_read_then_done), "its yes was used up"),
    ("a yes for good", functools.partial(check_approval, yes_for_good), "its yes was used up"),
    ("a yes to another question", functools.partial(check_approval, yes_to_the_latest), "nobody had said yes"),
    ("a yes that is tried again", functools.partial(check_approval, yes_tried_again), "its yes was used up"),
    ("called off too late", functools.partial(check_approval, called_off_too_late), "it had been called off"),
    ("a period marked after", functools.partial(check_subscription, period_marked_after), "was charged twice"),
    ("only the last period", functools.partial(check_subscription, only_the_last_period), "was charged twice"),
    ("resumed from scratch", functools.partial(check_subscription, resumed_from_scratch), "was charged twice"),
    ("charged though cancelled", functools.partial(check_subscription, never_cancelled), "had been cancelled"),
    ("taken up after the end", functools.partial(check_subscription, taken_up_after_the_end), "had been cancelled"),
    ("an order marked after", functools.partial(check_order, order_marked_after), "was issued twice"),
    ("two payments, two orders", functools.partial(check_order, order_told_apart_by_payment), "was issued twice"),
    ("an order for any amount", functools.partial(check_order, order_for_any_amount), "it costs 100"),
    ("issued though cancelled", functools.partial(check_order, order_never_cancelled), "had been cancelled|had been issued"),
    ("cancelled in two steps", functools.partial(check_order, order_cancelled_in_two_steps), "had been cancelled|had been issued"),
    ("issued again after a refund", functools.partial(check_order, order_forgets_that_it_was_issued), "was issued twice"),
    ("paid back, and never paid", functools.partial(check_order, order_paid_back_unpaid), "nothing had been paid"),
    ("an order paid back twice", functools.partial(check_order, order_paid_back_twice), "only 100 was paid"),
    ("a budget checked, then spent", functools.partial(check_agent, agent_checks_then_pays), "the budget is 100"),
    ("a call paid once, done twice", functools.partial(check_agent, agent_pays_once), "the budget is 100"),
    ("an agent that goes on", functools.partial(check_agent, agent_cant_be_stopped), "had been stopped"),
    ("an agent that is trusted", functools.partial(check_agent, agent_is_trusted), "nobody was asked"),
    ("an agent, and two clicks", functools.partial(check_agent, agent_clicked_twice), "its yes was used up"),
    ("a yes for the session", functools.partial(check_agent, agent_asks_for_the_session), "nobody had said yes"),
    ("half a transfer", lambda **o: check_rule(lambda w: transfer(w, False), **o), "there is 90 in all"),
    ("counted twice", lambda **o: check_rule(counted_twice, crashes=False, **o), "it says False"),
] + [
    ("processes: a handler in two steps", functools.partial(check_handler, adds_in_two_steps, **real), CALM),
    ("processes: a lock of one process", functools.partial(races_only, under_a_lock_of_one_process, **real), CALM),
    ("processes: a lock file", functools.partial(check_handler, under_a_lock_file, **real), CALM),
    ("processes: an async race", functools.partial(races_only, reads_then_writes, **real), CALM),
    ("processes: half a transfer", lambda **o: check_rule(lambda w: transfer(w, False), **real, **o), "there is 90 in all"),
] * hasattr(os, "fork")
RIGHT = [
    ("a handler with an inbox", functools.partial(check_handler, with_an_inbox)),
    ("a handler that sets a value", functools.partial(check_handler, sets_a_value)),
    ("a request in one query", functools.partial(once_each, in_one_query)),
    ("a request that checks the version", functools.partial(once_each, by_version)),
    ("two limits of time", functools.partial(check_handler, reminds_and_expires)),
    ("a long lease that others wait for", functools.partial(check_handler, waits_for_a_long_lease)),
    ("a hold that expires", functools.partial(check_handler, expires)),
    ("a lease for a delivery", lambda **o: check_job(by_delivery, must_finish=True, **o)),
    ("a lock", lambda **o: check_job(under_a_lock, must_finish=True, **o)),
    ("a lock by hand", lambda **o: check_job(lock_by_hand, must_finish=True, **o)),
    ("a transaction", lambda **o: check_job(in_a_transaction, must_finish=True, **o)),
    ("at most once", lambda **o: check_job(never_again, **o)),
    ("at most three tries", lambda **o: check_job(three_tries, limit=3, **o)),
    ("a fake in a global", lambda **o: check_job(fake_in_a_global, **o)),
    ("async", lambda **o: check_job(async_right, must_finish=True, **o)),
    ("a counter in one statement", lambda **o: check_limit(counted_together, 3, **o)),
    ("a refund with a key", lambda **o: check_refund(refund_with_a_key, **o)),
    ("a refund given up", lambda **o: check_refund(refund_given_up, **o)),
    ("a refund at most once", lambda **o: check_refund(refund_at_most_once, **o)),
    ("an async refund", lambda **o: check_refund(refund_async, **o)),
    ("a seat booked at once", lambda **o: check_booking(book_at_once, **o)),
    ("a seat held and confirmed", lambda **o: check_booking(lambda w: seats(w, confirm_at_once), hold_for=600, **o)),
    ("a hold that keeps its end", lambda **o: check_booking(hold_keeps_its_end, hold_for=600, **o)),
    ("a seat confirmed late", lambda **o: check_booking(lambda w: seats(w, confirm_late), hold_for=600, **o)),
    ("a yes that is claimed", functools.partial(check_approval, yes_claims)),
    ("a yes that is kept", functools.partial(check_approval, yes_is_kept)),
    ("an async yes", functools.partial(check_approval, yes_async)),
    ("a period that is claimed", functools.partial(check_subscription, period_claims)),
    ("a period as the key", functools.partial(check_subscription, period_is_the_key)),
    ("an async subscription", functools.partial(check_subscription, period_async)),
    ("an order that is claimed", functools.partial(check_order, order_claims)),
    ("an order as the key", functools.partial(check_order, order_is_the_key)),
    ("an async order", functools.partial(check_order, order_async)),
    ("an agent that reserves", functools.partial(check_agent, agent_reserves)),
    ("an agent with keys", functools.partial(check_agent, agent_with_keys)),
    ("an async agent", functools.partial(check_agent, agent_async)),
    ("a transfer in one piece", lambda **o: check_rule(lambda w: transfer(w, True), **o)),
    ("a lock file, without `kill -9`", functools.partial(check_handler, under_a_lock_file)),
] + [
    ("processes: a handler with an inbox", functools.partial(check_handler, with_an_inbox, **real)),
    ("processes: a handler that sets a value", functools.partial(check_handler, sets_a_value, **real)),
    ("processes: a request in one query", functools.partial(once_each, in_one_query, **real)),
    ("processes: a hold that expires", functools.partial(check_handler, expires, **real)),
    ("processes: two limits of time", functools.partial(check_handler, reminds_and_expires, **real)),
    ("processes: a lock that the system frees", functools.partial(once_each, under_a_lock_on_a_file, **real)),
    ("processes: a transfer in one piece", lambda **o: check_rule(lambda w: transfer(w, True), **real, **o)),
] * hasattr(os, "fork")


def naps(world):
    done = set()

    async def handle(message):
        await asyncio.sleep(0.4)  # really, as a client does before it asks again
        done.add(message.id)

    return handle, lambda: sorted(done)


def sleepers():
    """After a death, those who only sleep aren't taken for those who wait for good."""
    report = check_handler(naps, watch=ME, runs=12, seconds=60)
    assert report.runs, f"not one run ended in {report}"
    print(f"[ok] fine: a handler that naps, {report.runs} runs, {report.crashes} crashes", flush=True)


def counts_for_long(world):
    done = set()

    def handle(message):
        total = 0
        for row in range(1500):
            total += row
        done.add((message.id, total))

    return handle, lambda: sorted(done)


def long_loops():
    """Code that comes to thousands of lines isn't taken for code that never ends."""
    report = check_handler(counts_for_long, watch=ME, runs=40, seconds=60)
    print(f"[ok] fine: a handler with a long loop, {report.runs} runs, {report.crashes} crashes", flush=True)


def kept_by_the_dead(world):
    done, lock = set(), threading.Lock()

    def handle(message):
        lock.acquire()
        done.add(message.id)
        lock.release()

    return handle, lambda: sorted(done)


def locks_of_the_dead():
    """Somebody who waits for the lock of a dead worker spoils one run, and not those after it, as in Python 3.11."""
    report = check_handler(kept_by_the_dead, watch=ME, runs=20, seconds=60)
    print(f"[ok] fine: a lock that a dead worker keeps, {report.runs} runs, {report.crashes} crashes", flush=True)


def misuse():
    """What the checker can't check, it has to say so soon, and not call the code broken."""
    def loops(world):
        lock, free = asyncio.Lock(), [True]

        async def book(who):
            async with lock:
                await asyncio.sleep(0)
                return free and free.pop()

        return book

    async def nothing(world):
        return None

    patience, explore.HUNG = explore.HUNG, 1
    for check, expected in (
        (lambda: check_booking(loops, watch=ME, seconds=SECONDS), "event loop of its own"),
        (lambda: check_job(nothing, watch=ME), "can't be async"),
        (lambda: check_rule(lambda world: None, watch=ME), "(actions, rule)"),
        (lambda: check_approval(lambda world: None, watch=ME), "(run, approve)"),
        (lambda: check_subscription(lambda world: None, watch=ME), "(due, cancel)"),
        (lambda: check_order(lambda world, due: None, watch=ME), "(pay, cancel, refund)"),
        (lambda: check_order(order_async, due=0, watch=ME), "from 1"),
        (lambda: check_agent(lambda world, budget: None, watch=ME), "(call, approve)"),
        (lambda: check_agent(agent_async, budget=0, watch=ME), "from 1"),
        (lambda: check_handler(lambda world: None, watch=ME), "(actions, state)"),
        (lambda: check_handler(tells_the_time, watch=ME), "ended differently"),
        (lambda: check_handler(lambda world: (adds_each_time(world)[0], lambda: 1), watch=ME, seconds=1), "always the same"),
        (lambda: check_handler(lambda world: (adds_each_time(world)[0], lambda: None), watch=ME), "returned nothing"),
        (lambda: check_job(by_delivery, watch=ME, runs=0), "from 1"),
        (lambda: check_job(by_delivery, watch=ME, seed="12"), "no seed '12'"),
        (lambda: check_job(by_delivery, watch=ME, seed="abc-waits-1"), "no seed 'abc-waits-1'"),
        (lambda: check_job(by_delivery, watch=ME, seed="12-without-"), "no seed '12-without-'"),
        (lambda: check_handler(exits_by_itself, watch=ME, seconds=1, **real), "with exit code 3"),
        (lambda: check_handler(lambda world: (lambda message: None, lambda: threading.Lock()), watch=ME, **real), "pickle"),
    ):
        began = time.monotonic()
        try:
            report = check()
        except (RuntimeError, TypeError, ValueError) as error:
            assert expected in str(error), error
            assert time.monotonic() - began < 2 * SECONDS, "it took too long to say so"
            continue
        raise AssertionError(f"not refused: {expected}, {report}")
    before = set(threading.enumerate())
    try:
        check_handler(never_ends, watch=ME, crashes=False, seconds=SECONDS)
        raise SystemExit("a loop without an end wasn't found")
    except Broken as error:
        assert "never came to an end" in str(error), error
    time.sleep(0.5)
    assert set(threading.enumerate()) <= before, "a loop without an end still runs"
    explore.HUNG = patience
    print("[ok] what can't be checked is refused", flush=True)


def with_a_branch_nobody_takes(world):
    connect = database(world, "CREATE TABLE seen (id TEXT PRIMARY KEY)")

    def handle(message):
        with connect() as db:
            if message.id is None:
                raise ValueError(message)  # nobody comes here
            db.execute("INSERT OR IGNORE INTO seen VALUES (?)", (message.id,))

    def state():
        with connect() as db:
            return sorted(db.execute("SELECT id FROM seen"))

    return handle, state


def tells_what_it_missed():
    lines = Path(__file__).read_text(encoding="utf-8").splitlines()
    unseen = f"{Path(__file__).name}:{next(i for i, line in enumerate(lines, 1) if line.endswith('  # nobody comes here'))}"
    for options in ({}, real) if hasattr(os, "fork") else ({},):
        for runs in (3, 2000):
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always", TooFewRuns)
                report = check_handler(with_a_branch_nobody_takes, watch=ME, runs=runs, seconds=5 * SECONDS, **options)
            told = [each for each in caught if each.category is TooFewRuns]
            assert unseen in report.missed, report.missed
            assert report.complete == (runs == 2000) == (not told), (report, told)
            if told:
                assert "3 runs" in str(told[0].message) and told[0].filename == __file__, told[0]
            else:
                assert report.missed == [unseen], report.missed
        seed = check_handler(with_a_branch_nobody_takes, watch=ME, seed=1, **options)  # only that one, as asked
        assert seed.complete, seed
    print("[ok] says where nobody was stopped, and when the runs were too few", flush=True)


def leaves_out_what_a_story_does_not_need():
    for text, turns in (("12-without-0", (0,)), ("12-without-0-2.4.7-8", (0, 1, 2, 4, 7, 8))):
        assert checks.Short.read(text) == (12, turns) and str(checks.Short(12, turns)) == text, text
    plans, checks.plans = checks.plans, lambda *_: itertools.count(10**6)  # only runs that are up to chance
    try:
        for name, check, _ in WRONG:
            if name in ("two clicks", "a budget checked, then spent"):
                try:
                    raise SystemExit(f"{name}: not found in {check(watch=ME, seconds=20 * SECONDS)}")
                except Broken as error:
                    steps = len(re.findall(r"^ *\d+\. ", str(error), re.M))
                    assert steps <= 8, f"{name}: a story of {steps} steps\n{error}"
    finally:
        checks.plans = plans
    print("[ok] a story leaves out what it doesn't need", flush=True)


def goes_through_every_place():
    world = SimpleNamespace(_cutter=SimpleNamespace(proxies=[]))
    for places in (1, 99, 100, 101, 250, 5000):
        tried, complete, seen = [], [], set()
        for plan in checks.plans(tried, complete):
            if complete:
                break
            tried[:] = [SimpleNamespace(world=world, reached=plan.stop <= places)]
            seen.add((plan.what, plan.stop))
        assert complete == [places <= checks.STOPS], (places, complete)
        assert seen >= {(what, stop) for what in checks.WAYS for stop in range(1, min(places, checks.STOPS) + 1)}, places
    print("[ok] goes through every place, also of long code", flush=True)


def main():
    chosen = sys.argv[1] if len(sys.argv) > 1 else ""
    warnings.simplefilter("ignore", TooFewRuns)  # these checks are short
    print("judge:", "the proved core" if proved() else "the plain models")
    for name, check, expected in WRONG:
        if chosen != "right":
            began = time.monotonic()
            try:
                report = check(watch=ME, seconds=20 * SECONDS)  # it stops soon after it finds one
            except Broken as error:
                first = str(error).splitlines()[0]
                assert re.search(expected, first), f"{name}: found something else: {first}"
                seed = ast.literal_eval(str(error).rsplit("seed=", 1)[1])
                again = 0
                for _ in range(3):
                    try:
                        check(watch=ME, seed=seed)
                    except Broken:
                        again += 1
                assert again or "matter of milliseconds" in str(error), f"{name}: seed {seed} doesn't show it again"
                print(f"[ok] found: {name} ({time.monotonic() - began:.1f}s, seed {seed} again {again} of 3)", flush=True)
                continue
            sys.exit(f"{name}: not found in {report}")
    for name, check in RIGHT:
        if chosen != "wrong":
            for seconds in (SECONDS, 6 * SECONDS):  # a disk may be busy for a while, so it gets a second chance
                report = check(watch=ME, seconds=seconds)
                if report.acts > 15 and report.crashes > 5:
                    break
            else:
                sys.exit(f"{name}: hardly anything happened in {report}")
            print(f"[ok] fine: {name}, {report.runs} runs, {report.crashes} crashes{'' if report.complete else ', not every place'}", flush=True)
    left = [thread.name for thread in threading.enumerate() if thread.name.startswith("vow-check")]
    assert chosen != "wrong" or not left, f"threads were left behind: {left}"  # `lock_by_hand` may leave some
    assert not os.environ.get("VOW_CHECK_PLAIN") or not proved()
    if chosen != "right":
        leaves_out_what_a_story_does_not_need()
        goes_through_every_place()
        tells_what_it_missed()
        sleepers()
        long_loops()
        locks_of_the_dead()
        misuse()  # its workers wait for good


if __name__ == "__main__":
    main()
