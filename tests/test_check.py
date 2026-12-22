#!/usr/bin/env python3
"""The checker has to find each of these bugs, and to say nothing about the code that is right."""
import asyncio
import os
import re
import sqlite3
import sys
import threading
import time
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "python"))
from vow_check import explore  # noqa: E402
from vow_check import (  # noqa: E402
    Broken, WorkFailed, check_booking, check_job, check_limit, check_refund, check_rule, proved,
)

ME = [sys.modules[__name__]]
SECONDS = 4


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
WRONG = [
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
    ("half a transfer", lambda **o: check_rule(lambda w: transfer(w, False), **o), "there is 90 in all"),
    ("counted twice", lambda **o: check_rule(counted_twice, crashes=False, **o), "it says False"),
]
RIGHT = [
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
    ("a transfer in one piece", lambda **o: check_rule(lambda w: transfer(w, True), **o)),
]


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
        (lambda: check_job(by_delivery, watch=ME, runs=0), "from 1"),
    ):
        began = time.monotonic()
        try:
            report = check()
        except (RuntimeError, TypeError, ValueError) as error:
            assert expected in str(error), error
            assert time.monotonic() - began < 2 * SECONDS, "it took too long to say so"
            continue
        raise AssertionError(f"not refused: {expected}, {report}")
    explore.HUNG = patience
    print("[ok] what can't be checked is refused", flush=True)


def main():
    chosen = sys.argv[1] if len(sys.argv) > 1 else ""
    print("judge:", "the proved core" if proved() else "the plain models")
    for name, check, expected in WRONG:
        if chosen != "right":
            began = time.monotonic()
            try:
                report = check(watch=ME, seconds=10 * SECONDS)  # it stops soon after it finds one
            except Broken as error:
                first = str(error).splitlines()[0]
                assert re.search(expected, first), f"{name}: found something else: {first}"
                seed = int(re.search(r"seed=(\d+)", str(error)).group(1))
                again = 0
                for _ in range(3):
                    try:
                        check(watch=ME, seed=seed)
                    except Broken:
                        again += 1
                assert again, f"{name}: seed {seed} doesn't show it again"
                print(f"[ok] found: {name} ({time.monotonic() - began:.1f}s, seed {seed} again {again} of 3)", flush=True)
                continue
            sys.exit(f"{name}: not found in {report}")
    for name, check in RIGHT:
        if chosen != "wrong":
            report = check(watch=ME, seconds=SECONDS)
            assert report.acts > 15 and report.crashes > 5, f"{name}: hardly anything happened in {report}"
            print(f"[ok] fine: {name}, {report.runs} runs, {report.crashes} crashes", flush=True)
    left = [thread.name for thread in threading.enumerate() if thread.name.startswith("vow-check")]
    assert chosen != "wrong" or not left, f"threads were left behind: {left}"  # `lock_by_hand` may leave some
    assert not os.environ.get("VOW_CHECK_PLAIN") or not proved()
    if chosen != "right":
        misuse()  # its workers wait for good


if __name__ == "__main__":
    main()
