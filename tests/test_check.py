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
from vow_check import Broken, WorkFailed, check_job, check_limit, proved  # noqa: E402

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


# Right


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
]


def main():
    chosen = sys.argv[1] if len(sys.argv) > 1 else ""
    print("judge:", "the proved core" if proved() else "the plain models")
    for name, check, expected in WRONG:
        if chosen != "right":
            began = time.monotonic()
            try:
                report = check(watch=ME, seconds=SECONDS)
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
            assert report.acts > 15 and report.crashes > 15, f"{name}: hardly anything happened in {report}"
            print(f"[ok] fine: {name}, {report.runs} runs, {report.crashes} crashes", flush=True)
    left = [thread.name for thread in threading.enumerate() if thread.name.startswith("vow-check")]
    assert chosen != "wrong" or not left, f"threads were left behind: {left}"  # `lock_by_hand` may leave some
    assert not os.environ.get("VOW_CHECK_PLAIN") or not proved()


if __name__ == "__main__":
    main()
