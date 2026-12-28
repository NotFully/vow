#!/usr/bin/env python3
"""Kills the example hosts at every point, races them and lets the other side fail, and counts the money.

vow-check then looks for what these tests didn't think of, and takes longer with --full.

The journal is in SQLite, or in Postgres if VOW_POSTGRES names one, such as postgres:secret@localhost:5432/postgres.
Each file is a schema there, and all schemas that begin with vow_test_ are dropped!
"""
import collections
import hashlib
import os
import pathlib
import random
import signal
import sqlite3
import sys
import tempfile
import threading
import time
import warnings

sys.dont_write_bytecode = True
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "python"))
import example_host  # noqa: E402
from example_host import (  # noqa: E402
    act, bill, cancel, catch_up, confirm, give_back, guarded, hold, order, refund, release, revoke, settle, stop, take, work,
)
from vow_check import Broken, TooFewRuns, check_agent, check_booking, check_handler, check_job, check_limit, check_order, check_rule, check_subscription  # noqa: E402
from vow_core import Core, Journal, Unfinished, journal as sqlite_journal  # noqa: E402


SECONDS = 60  # with --full, for each check
POSTGRES = os.environ.get("VOW_POSTGRES")
JOURNALS = [sqlite_journal]
if POSTGRES:
    import psycopg
    from vow_core import postgres

    JOURNALS.append(postgres)

    def connect(schema="public", address=None):
        who, _, there = POSTGRES.rpartition("@")
        url = f"postgresql://{who}@{address or there.partition('/')[0]}/{there.partition('/')[2]}"
        return psycopg.connect(url, autocommit=True, options=f"-c search_path={schema}")

    def schema_of(path):
        return "vow_test_" + hashlib.sha256(str(path).encode()).hexdigest()[:16]

    def drop_all():
        with connect() as db:
            for (name,) in db.execute("SELECT nspname FROM pg_namespace WHERE nspname LIKE 'vow\\_test\\_%'").fetchall():
                db.execute(f"DROP SCHEMA {name} CASCADE")

    class Journal(postgres.PostgresJournal):  # noqa: F811
        """Takes a path, like the journal in SQLite, so that every test below can run on both."""

        def __init__(self, path, *words, address=None, **more):
            db = connect(schema_of(path), address)
            if db.execute("SELECT to_regnamespace(%s)", (schema_of(path),)).fetchone() == (None,):
                try:
                    db.execute(f"CREATE SCHEMA {schema_of(path)}")
                except (psycopg.errors.DuplicateSchema, psycopg.errors.UniqueViolation):
                    pass  # another worker was faster
            super().__init__(db, *words, **more)


class Crash(BaseException):
    pass


class Fuse:
    """Kills the host at the n-th place where it could die."""

    def __init__(self, n):
        self.left = n

    def __call__(self):
        self.left -= 1
        if self.left == 0:
            raise Crash


class Late(Journal):
    """Somebody calls the effect off just after the core has decided on it, and before this worker begins."""

    def __init__(self, *words, call_off, **more):
        super().__init__(*words, **more)
        self.call_off = call_off

    def tell(self, *words, **more):
        decision = super().tell(*words, **more)
        assert self.call_off() == []
        return decision


class Fragile(Journal):
    def __init__(self, path, core, redo, fuse, performs=None):
        super().__init__(path, core, redo, performs=performs)
        self.fuse = fuse

    def tell(self, *words, **more):
        self.fuse()
        decision = super().tell(*words, **more)
        self.fuse()
        return decision

    def begin(self, decision):
        self.fuse()
        yes = super().begin(decision)
        self.fuse()
        return yes

    def finish(self, *words):
        self.fuse()
        super().finish(*words)
        self.fuse()


def refunds(path):
    return Journal(path, Core("refund"), False, performs={"send_back"})


def crash_actions(folder):
    """Once the yes is used up, the action is done, or a person can see that it may not be."""
    for n in range(1, 100):
        fuse, done, path, crashed = Fuse(n), [], folder / f"action{n}.db", False
        journal = Journal(path, Core("approval"), False, performs={"execute"})
        journal.tell("A", None, f"approve {act(journal, 'A', None)[1]}")

        def do():
            fuse()
            done.append(1)
            fuse()

        try:
            act(Fragile(path, Core("approval"), False, fuse, {"execute"}), "A", do)
        except Crash:
            crashed = True
        allowed = journal.peek("A", None, "run")[0] == "execute"
        assert len(done) <= 1 and (allowed or done or journal.undone()), (n, done)
        assert not (allowed and (done or journal.undone())), (n, done)
        if not crashed:
            assert done and not journal.undone()
            return n - 1


def settled(folder):
    """A person settles a try that a worker is still at. No money leaves unseen."""
    # Before the worker has begun: it doesn't ask the bank about this try, but goes on with the next.
    journal, sent = refunds(folder / "settled.db"), []

    class Slow(Journal):
        def tell(self, *words, **more):
            decision = super().tell(*words, **more)
            if decision.effect[:2] == ("send_back", 1):
                assert settle(journal, *journal.undone(), sent=False) == ("go_on",)
            return decision

    slow = Slow(folder / "settled.db", Core("refund"), False, performs={"send_back"})
    assert refund(slow, "T", 5000, lambda ticket: True, lambda *_: sent.append(1) or True) == ("done",)
    assert sent == [1] and not journal.undone()

    # While the bank is at it: the person was wrong, so the try is on the list again.
    def bank(ticket, amount):
        (decision,) = journal.undone()
        assert settle(journal, decision, sent=False) == ("go_on",) and not journal.undone()
        return True

    assert refund(journal, "U", 5000, lambda ticket: True, bank) == ("check_by_hand", 1)
    (decision,) = journal.undone()
    assert settle(journal, decision, sent=True) == ("done",) and not journal.undone()


def crash_refunds(folder):
    points = 0
    for n in range(1, 100):
        fuse, sent = Fuse(n), []

        def provider(ticket):
            fuse()
            fuse()  # the ticket is taken back, and the answer is lost
            return True

        def bank(ticket, amount):
            fuse()
            sent.append(amount)
            fuse()
            return True

        path, crashed, result = folder / f"refund{n}.db", False, None
        while result is None:
            try:
                result = refund(Fragile(path, Core("refund"), False, fuse, {"send_back"}), "T", 5000, provider, bank)
            except Crash:
                crashed = True
        assert len(sent) <= 1, (n, sent)
        assert result == ("done",) and sent or result == ("check_by_hand", 1), (n, result, sent)
        journal = refunds(path)
        stuck = journal.undone()
        assert [d.effect for d in stuck] == ([] if result == ("done",) else [("send_back", 1, 5000)]), (n, result, stuck)
        for decision in stuck:  # a person asks the bank, and then the refund comes to its end
            settle(journal, decision, bool(sent))
            assert refund(journal, "T", 5000, provider, bank) == ("done",) and sent == [5000] and not journal.undone()
        if not crashed:
            assert result == ("done",)
            return points
        points += 1


def crash_orders(folder):
    for n in range(1, 100):
        fuse, calls = Fuse(n), []

        def shop(name, effect, key):
            fuse()
            calls.append((key, effect))
            fuse()
            return True

        path, crashed = folder / f"order{n}.db", False
        # The bank sends each webhook until the host has answered.
        for command, key in [("pay 7 5000", "a"), ("pay 7 5000", "b"), ("refund 1 2000", "c"), ("refund 1 2000", "d")]:
            while True:
                try:
                    journal = Fragile(path, Core("order"), True, fuse)
                    catch_up(journal, shop)
                    order(journal, "O", 5000, command, key, shop)
                    break
                except Crash:
                    crashed = True
        catch_up(Journal(path, Core("order"), True), shop)
        # The shop and the bank know a repeated call by its key.
        assert sorted(effect for _, effect in dict(calls).items()) == [("issue",), ("send_back", 1, 2000)], (n, calls)
        if not crashed:
            return n - 1


def crash_bills(folder):
    for n in range(1, 100):
        fuse, calls = Fuse(n), []

        def bank(name, effect, key):
            fuse()
            calls.append((key, effect))
            fuse()
            return True

        path, crashed = folder / f"bill{n}.db", False
        for period in (1, 1, 2, 1):  # the scheduler asks again, and late
            while True:
                try:
                    bill(Fragile(path, Core("subscription"), True, fuse), "S", period, bank)
                    break
                except Crash:
                    crashed = True
        catch_up(Journal(path, Core("subscription"), True), bank)
        assert list(dict(calls).values()) == [("charge", 1), ("charge", 2)], (n, calls)
        if not crashed:
            return n - 1


def cancelled(folder):
    """A cancellation calls off a charge that hasn't begun, and says which one has. Neither is ever repeated."""
    path, calls = folder / "cancelled.db", []
    journal = Journal(path, Core("subscription"), True)
    bank = lambda name, effect, key: calls.append(effect[1]) or True  # noqa: E731

    slow = journal.tell("S", "subscription", "due 1")
    assert cancel(journal, "S") == [] and not journal.begin(slow)
    assert catch_up(journal, bank) == set() and bill(journal, "S", 2, bank) == "inactive" and not calls
    late = Late(path, Core("subscription"), True, call_off=lambda: cancel(journal, "L"))
    assert bill(late, "L", 1, bank) == "called off" and not calls

    def dies(name, effect, key):
        calls.append(effect[1])
        assert [d.effect for d in cancel(Journal(path, Core("subscription"), True), "S")] == [("charge", 3)]
        raise Crash

    journal.finish(journal.tell("S", None, "resume"))
    try:
        bill(journal, "S", 3, dies)
        raise AssertionError
    except Crash:
        pass
    assert not journal.undone() and [d.effect for d in journal.overtaken()] == [("charge", 3)]
    journal.finish(journal.tell("S", None, "resume"))
    assert [bill(journal, "S", period, bank) for period in (3, 4)] == ["past", "charge"] and calls == [3, 4]
    assert bill(journal, "S", 5, lambda *_: False) == "declined" and [d.effect for d in journal.declined()] == [("charge", 5)]


def agents(path):
    return Journal(path, Core("agent"), False, performs={"perform"})


def ready(journal, name="A"):
    """An agent with a yes to its action 7."""
    question = guarded(journal, name, 100, 7, 10, None)
    assert question[0] == "ask_person" and question[2:] == (7, 10), question
    assert journal.tell(name, None, f"confirm {question[1]}").effect == ("confirmed", question[1])


def crash_agents(folder):
    """A yes is good for one time, and a person can see if it was used up for nothing."""
    for n in range(1, 100):
        fuse, done, path, crashed = Fuse(n), [], folder / f"agent{n}.db", False
        journal = agents(path)
        ready(journal)

        def do(action):
            fuse()
            done.append(action)
            fuse()

        try:
            guarded(Fragile(path, Core("agent"), False, fuse, {"perform"}), "A", 100, 7, 10, do)
        except Crash:
            crashed = True
        allowed = journal.peek("A", None, "act 7 10")[0] == "perform"
        assert done in ([], [7]) and (allowed or done or journal.undone()), (n, done)
        assert not (allowed and (done or journal.undone())), (n, done)
        if not crashed:
            assert done and not journal.undone()
            return n - 1


def stopped(folder, rounds):
    """After a stop nothing begins, and the stop says what had begun."""
    path, done = folder / "stopped.db", []
    journal = agents(path)
    assert stop(journal, "new") == [] and guarded(journal, "new", 100, 7, 10, done.append) == ("stopped",)
    ready(journal)
    slow = journal.tell("A", None, "act 7 10")
    assert slow.effect == ("perform", 1, 7, 10) and stop(journal, "A") == [] and not journal.begin(slow)
    ready(journal, "L")
    late = Late(path, Core("agent"), False, performs={"perform"}, call_off=lambda: stop(journal, "L"))
    assert guarded(late, "L", 100, 7, 10, done.append) == ("called off",) and not done
    for i in range(rounds):
        name, done, gate, late = f"R{i}", [], threading.Barrier(2), random.random() / 300
        ready(journal, name)

        def work():
            mine = agents(path)
            gate.wait()
            guarded(mine, name, 100, 7, 10, lambda action: (time.sleep(random.random() / 1000), done.append(action)))

        worker = threading.Thread(target=work)
        worker.start()
        gate.wait()
        time.sleep(late)
        begun, before = stop(journal, name), len(done)
        worker.join()
        assert len(done) <= 1 and (len(done) == before or begun), (i, begun, done)
        assert guarded(journal, name, 100, 7, 10, done.append) == ("stopped",)


def race(folder, rounds):
    for i in range(rounds):
        sent, results, gate = [], [], threading.Barrier(2)

        def bank(ticket, amount):
            sent.append(amount)
            time.sleep(random.random() / 500)
            return True

        def work():
            journal = Journal(folder / "race.db", Core("refund"), False)
            gate.wait()
            time.sleep(random.random() / 500)
            results.append(refund(journal, f"T{i}", 5000, lambda ticket: True, bank))

        workers = [threading.Thread(target=work) for _ in range(2)]
        [worker.start() for worker in workers]
        [worker.join() for worker in workers]
        assert len(sent) == 1 and len(results) == 2 and ("done",) in results, (sent, results)


def race_orders(folder, rounds):
    """Two workers get the same webhooks. The shop is slow, sometimes fails, and knows a repeated call by its key."""
    for i in range(rounds):
        done, gate, r = {}, threading.Barrier(2), random.Random(i)

        def shop(name, effect, key):
            time.sleep(random.random() / 1000)
            if r.random() < 0.2:
                raise TimeoutError
            done.setdefault(key, effect)
            if r.random() < 0.2:
                raise TimeoutError
            return True

        def work():
            journal = Journal(folder / "orders.db", Core("order"), True)
            gate.wait()
            for command, source in [("pay 7 5000", "a"), ("refund 1 5000", "b")]:
                while True:
                    try:
                        order(journal, f"O{i}", 5000, command, source, shop)
                        break
                    except TimeoutError:
                        catch_up(journal, shop)

        workers = [threading.Thread(target=work) for _ in range(2)]
        [worker.start() for worker in workers]
        [worker.join() for worker in workers]
        assert list(done.values()) == [("issue",), ("send_back", 1, 5000)], done


def confirmed_each_time(folder):
    """The bank declines. Each confirmation by a person allows one more try, however often they click."""
    journal, sent = refunds(folder / "confirm.db"), []
    answers = iter([False, False, True])

    def bank(ticket, amount):
        sent.append(amount)
        return next(answers)

    def again():
        return refund(journal, "T", 5000, lambda ticket: True, bank), len(sent)

    def click(number):
        return settle(journal, tries[number - 1], sent=False)[0]

    assert [again(), again()] == [(("check_by_hand", 1), 1)] * 2
    tries = journal.undone()
    assert [click(1), click(1)] == ["go_on", "go_on"]
    assert not journal.undone() and again() == (("check_by_hand", 2), 2)
    tries += journal.undone()
    assert [click(1), again()] == ["check_by_hand", (("check_by_hand", 2), 2)]  # a late second click
    assert [click(2), again(), again()] == ["go_on", (("done",), 3), (("done",), 3)]
    assert [d.effect[1] for d in tries] == [1, 2] and not journal.undone()


def older_first(folder):
    """An effect that a crash or an error left open is performed before anything newer, or not at all."""
    journal, calls, broken = Journal(folder / "older.db", Core("order"), True), collections.OrderedDict(), {"O"}

    def shop(name, effect, key):
        if name in broken:
            raise TimeoutError
        calls.setdefault(key, (name, effect[0]))
        return effect[0] != "send_back"

    pay = ("O", 5000, "pay 7 5000", "a", shop)
    try:
        order(journal, *pay)
        raise AssertionError
    except TimeoutError:
        pass
    order(journal, "P", 5000, "pay 8 5000", "a", shop)
    try:
        journal.tell("O", "order 5000", "refund 1 5000", "b")
        raise AssertionError
    except Unfinished:
        pass
    assert catch_up(journal, shop) == {"O"}
    broken.clear()
    assert order(journal, *pay) == "seen before"  # the bank sends it again, and that buys the tickets
    assert order(journal, "O", 5000, "refund 1 5000", "b", shop) == "declined"
    assert list(calls.values()) == [("P", "issue"), ("O", "issue"), ("O", "send_back")]
    assert [d.process for d in journal.declined()] == ["O"] and not journal.undone()
    for start, command, source in [("order 6000", "cancel", "c"), ("order 5000", "cancel", "a")]:
        try:
            journal.tell("O", start, command, source)
            raise AssertionError
        except ValueError:
            pass


def fork(action):
    """Runs this in a process of its own, which can really be killed."""
    child = os.fork()
    if child == 0:
        try:
            action()
        finally:
            os._exit(0)
    return child


def said(path):
    return path.read_text().split() if path.exists() else []


def kill_workers(folder, rounds):
    """Workers are killed at random moments, inside the journal too. Each job ends, and never starts too often."""
    path, ends = folder / "killed.db", collections.Counter()
    Journal(path, Core("job"), False)
    for i in range(rounds):
        r, starts, tries = random.Random(i), folder / f"starts{i}", 0
        deadly = r.random() < 0.3  # this job kills every worker

        def do(number):
            with open(starts, "a") as file:
                file.write(f"{number}\n")
            time.sleep(r.random() / 300)
            if deadly:
                os.kill(os.getpid(), signal.SIGKILL)

        while True:
            tries += 1
            assert tries < 200, "the job is stuck"
            child = fork(lambda: work(Journal(path, Core("job"), False), f"J{i}", 3, do, lease=0.02))
            if r.random() < 0.6:
                time.sleep(r.random() / 60)
                os.kill(child, signal.SIGKILL)
            os.waitpid(child, 0)
            state = Journal(path, Core("job"), False).peek(f"J{i}", "job 3", "next")
            if state[0] in ("finished", "give_up"):
                break
        begun = said(starts)
        assert len(begun) == len(set(begun)) <= 3, begun  # no try starts twice, and none after the third
        os.waitpid(fork(lambda: work(Journal(path, Core("job"), False), f"J{i}", 3, do, lease=0.02)), 0)
        assert said(starts) == begun, "it started again after its end"
        assert not deadly or state[0] == "give_up"
        ends[state[0]] += 1
    return ends


def race_workers(folder, rounds):
    """Four healthy processes want the same job, and one gets it."""
    path = folder / "raced.db"
    Journal(path, Core("job"), False)
    for i in range(rounds):
        starts = folder / f"raced{i}"

        def do(number):
            with open(starts, "a") as file:
                file.write(f"{number}\n")
            time.sleep(0.01)

        children = [fork(lambda: work(Journal(path, Core("job"), False), f"J{i}", 3, do, lease=60)) for _ in range(4)]
        [os.waitpid(child, 0) for child in children]
        assert said(starts) == ["1"], said(starts)


def late_worker(folder):
    """A slow worker is taken for dead, and another starts. The slow one's success still ends the job."""
    now, tries = [0.0], []
    journal = Journal(folder / "late.db", Core("job"), False, clock=lambda: now[0])

    def do(number):
        tries.append(number)
        if number == 1:
            now[0] += 100
            work(journal, "J", 5, fail, lease=60)

    def fail(number):
        tries.append(number)
        raise OSError

    assert work(journal, "J", 5, do, lease=60) == ("finished",)
    assert work(journal, "J", 9, do, lease=60) == ("finished",) and tries == [1, 2]  # and the new limit does no harm


def hold_lock(path):
    """Holds the lock of process A for a moment."""
    if POSTGRES:
        db = connect(schema_of(path))
        db.execute("BEGIN")
        db.execute("SELECT 1 FROM vow_processes WHERE name = 'A' FOR UPDATE")
    else:
        db = sqlite3.connect(path, isolation_level=None)
        db.execute("BEGIN IMMEDIATE")
    time.sleep(0.02)


def interrupted(folder):
    """A signal while waiting for the lock doesn't leave the file locked."""

    class Timeout(Exception):
        pass

    def ring(*_):
        raise Timeout

    path = folder / "interrupted.db"
    waiting, other = Journal(path, Core("approval"), False), Journal(path, Core("approval"), False)
    signal.signal(signal.SIGALRM, ring)
    for i in range(30):
        holder = fork(lambda: hold_lock(path))
        time.sleep(0.005)
        signal.setitimer(signal.ITIMER_REAL, 0.001 + i / 1000)
        try:
            try:
                waiting.tell("A", "approval", "run")
            finally:
                signal.setitimer(signal.ITIMER_REAL, 0)
        except Timeout:  # it can also ring just before it is turned off
            pass
        os.waitpid(holder, 0)
        if POSTGRES and waiting.db.closed:  # psycopg can't go on with a connection after every signal
            waiting = Journal(path, Core("approval"), False)
        assert not POSTGRES and not waiting.db.in_transaction or POSTGRES and waiting.db.info.transaction_status == 0
        other.tell("A", "approval", "run")


def revoked(folder):
    """A revocation calls off what hasn't begun, says what has, and does so only if the core agrees."""
    path, done = folder / "revoked.db", []
    journal = Journal(path, Core("approval"), False)

    def allow():
        journal.tell("A", "approval", f"approve {act(journal, 'A', None)[1]}")

    allow()
    decision = journal.tell("A", "approval", "run")  # and this worker is slow
    assert decision.effect == ("execute", 1) and revoke(journal, "A") == [] and not journal.begin(decision)
    allow()

    def meanwhile():
        assert [d.effect for d in revoke(Journal(path, Core("approval"), False), "A")] == [("execute", 3)]
        done.append(1)

    assert act(journal, "A", meanwhile) == ("done",) and done == [1]
    assert [d.effect for d in journal.overtaken("A")] == [("execute", 3)]  # and it stays on the list
    allow()
    first = journal.tell("A", "approval", "run")
    assert journal.begin(first) and not journal.begin(first)  # only one worker may do it
    assert [d.key for d in journal.undone()] == [first.key]

    # An order that is paid can't be cancelled, so the purchase isn't called off. Nor by an old command that comes again.
    orders, bought = Journal(folder / "paid.db", Core("order"), True), []
    orders.tell("O", "order 5000", "pay 7 5000", "bank:1")
    try:
        orders.tell("O", None, "cancel", "ann:1", overtakes="cancelled")
        raise AssertionError
    except Unfinished:
        pass
    catch_up(orders, lambda name, effect, key: bought.append(name) or True)
    assert bought == ["O"]
    approvals = Journal(folder / "again.db", Core("approval"), False)
    approvals.tell("A", "approval", "revoke", "ann:77", overtakes="revoked")
    question = approvals.tell("A", None, "run").effect[1]
    approvals.tell("A", None, f"approve {question}")
    allowed = approvals.tell("A", None, "run")
    assert not approvals.tell("A", None, "revoke", "ann:77", overtakes="revoked").new and approvals.begin(allowed)


def older_files(folder):
    """A file of an older journal is refused. It would look empty, and its refunds would be paid again."""
    for name, table in [("one", "commands (process, effect)"), ("two", "vow_commands (process, effect)"), ("three", "vow_version (version)")]:
        path = folder / f"{name}.db"
        db = sqlite3.connect(path)
        db.execute(f"CREATE TABLE {table}")
        if name == "three":
            db.execute("INSERT INTO vow_version VALUES (99)")
        db.commit()
        db.close()
        try:
            Journal(path, Core("refund"), False)
            raise AssertionError(name)
        except ValueError:
            pass


def only_postgres(folder):
    def refused(open_journal):
        try:
            open_journal()
            raise AssertionError
        except ValueError:
            pass

    path = folder / "postgres.db"
    children = [fork(lambda: Journal(path, Core("job"), False).tell("J", "job 3", "next")) for _ in range(8)]
    [os.waitpid(child, 0) for child in children]
    journal = Journal(path, Core("job"), False)
    assert journal._run("SELECT count(*) FROM vow_commands").fetchone() == (8,)
    print("[ok] Postgres: eight workers at once make the tables once")

    raw = connect(schema_of(path))
    raw.execute("SET synchronous_commit = off")
    refused(lambda: postgres.PostgresJournal(raw, Core("job"), False))
    raw.execute("SET synchronous_commit = on")
    raw.autocommit = False
    refused(lambda: postgres.PostgresJournal(raw, Core("job"), False))
    raw.autocommit = True
    mine = postgres.PostgresJournal(raw, Core("job"), False)
    raw.execute("BEGIN")
    refused(lambda: mine.tell("J", None, "next"))
    raw.execute("ROLLBACK")
    raw.execute("SET default_transaction_isolation = 'serializable'")
    raw.row_factory = psycopg.rows.dict_row
    assert mine.tell("J", None, "next").effect == ("busy", 1)
    print("[ok] Postgres: a connection that could lose or repeat a decision is refused")

    # A slow core holds up its own process, and no other. A worker that falls silent is cut off.
    journal.tell("K", "job 3", "next")
    raw.execute("BEGIN")
    raw.execute("SELECT 1 FROM vow_processes WHERE name = 'J' FOR UPDATE")
    hasty = Journal(path, Core("job"), False, timeout=0.2)
    assert hasty.tell("K", None, "next").effect == ("busy", 1)
    try:
        hasty.tell("J", None, "next")
        raise AssertionError
    except psycopg.errors.LockNotAvailable:
        pass
    raw.execute("ROLLBACK")
    assert hasty.tell("J", None, "next").effect == ("busy", 1)

    class Silent(Core):
        def decide_many(self, histories, timeout=30):
            time.sleep(0.6)
            return super().decide_many(histories, timeout)

    before = journal._run("SELECT count(*) FROM vow_commands").fetchone()
    silent = Journal(path, Silent("job"), False, timeout=0.2)
    try:
        silent.tell("J", None, "next")
        raise AssertionError
    except psycopg.Error:
        assert silent.db.closed
    assert journal._run("SELECT count(*) FROM vow_commands").fetchone() == before
    print("[ok] Postgres: a slow worker holds up only its own process, and not for ever")

    journal._run("UPDATE vow_version SET version = 99")
    refused(lambda: Journal(path, Core("job"), False))
    print("[ok] Postgres: tables of another version are refused")


def shared_file(folder):
    """Two cores in one file don't touch each other's effects. A core that decides otherwise is noticed."""
    path = folder / "shared.db"
    orders, stock = Journal(path, Core("order"), True), Journal(path, Core("stock"), True)
    given = stock.tell("same name", "stock 1", "take 1", "request 1")
    order(orders, "same name", 5000, "pay 7 5000", "request 1", lambda *_: True)
    assert catch_up(orders, None) == set() and [d.key for d in stock.undone()] == [given.key]
    stock.finish(given)
    again = stock.tell("same name", "stock 1", "take 1", "request 1")
    assert again.effect == ("given", 1) and again.key == given.key and not again.new

    class Other(Core):
        def decide_many(self, histories, timeout=30):
            return [[("given", 2) for _ in commands] for _, commands in histories]

    try:
        Journal(path, Other("stock"), True).tell("same name", None, "take 1")
        raise AssertionError
    except ValueError:
        pass


class Notes:
    """What the outside world has seen: a file that outlives every worker. It takes each key once."""

    def __init__(self, path):
        self.path = path
        self._run("CREATE TABLE notes (what TEXT, key TEXT UNIQUE)")

    def _run(self, *query):
        db = sqlite3.connect(self.path, timeout=30)
        try:
            with db:
                return db.execute(*query).fetchall()
        finally:
            db.close()

    def add(self, what, key=None):
        self._run("INSERT OR IGNORE INTO notes VALUES (?, ?)", (what, key))
        return True

    def all(self):
        return [what for (what,) in self._run("SELECT what FROM notes ORDER BY what")]


def opener(world, core, redo=False, performs=None, kind=None):
    """Opens the same journal for each worker, on the checker's clock."""
    kind = kind or getattr(world, "kind", Journal)
    if POSTGRES:
        drop_all()  # what earlier runs have left would fill the disk
    return lambda: kind(world.folder / "journal.db", Core(core), redo, clock=world.clock, performs=performs)


def job_once(kind=Journal):
    def make(world):
        opened = opener(world, "job", kind=kind)
        return lambda message, do: work(opened(), "J", 3, lambda number: do(), lease=60)

    return make


def job_killed(world):
    opened, starts = opener(world, "job"), Notes(world.folder / "starts.db")

    def rule():
        begun = starts.all()
        assert len(begun) == len(set(begun)) <= 3, f"a try started twice, or there were too many: {begun}"

    return lambda message: work(opened(), "J", 3, lambda number: starts.add(str(number)), lease=60), rule


def refund_killed(performs):
    def make(world):
        opened, sent = opener(world, "refund", performs=performs), Notes(world.folder / "bank.db")

        def rule():
            journal = opened()
            stuck, state = journal.undone(), journal.peek("T", "external 5000", "next")[0]
            assert len(sent.all()) <= 1, "the money left twice"
            assert not sent.all() or state in ("done", "check_by_hand"), "the money left, and the core doesn't know"
            assert bool(stuck) == (state == "check_by_hand"), "a person isn't told to look, or is told so for nothing"

        return lambda message: refund(opened(), "T", 5000, lambda ticket: True, lambda *_: sent.add("sent")), rule

    return make


def action_killed(world):
    opened, done = opener(world, "approval", performs={"execute"}), Notes(world.folder / "done.db")
    first = opened()
    first.tell("A", None, f"approve {act(first, 'A', None)[1]}")
    first.db.close()  # workers are copies of this process, and must not share it

    def rule():
        journal = opened()
        allowed = journal.peek("A", None, "run")[0] == "execute"
        assert len(done.all()) <= 1, "it was done twice"
        assert allowed or done.all() or journal.undone(), "the yes is used up, and nobody can see that nothing was done"

    return lambda message: act(opened(), "A", lambda: done.add("done")), rule


def orders_killed(world):
    opened, bought = opener(world, "order", redo=True), Notes(world.folder / "shop.db")

    def handle(message):
        shop = lambda name, effect, key: bought.add(f"{name} {effect[0]}", key)  # noqa: E731
        order(opened(), message.id, 5000, "pay 7 5000", f"bank:{message.id}", shop)

    return handle, bought.all


def cut(host):
    """The same host, and its connections to Postgres are cut too. The worker starts again, as HOST.md says."""

    def make(world):
        address = world.proxy(POSTGRES.rpartition("@")[2].partition("/")[0])

        class Cut(Journal):
            def __init__(self, *words, **more):
                super().__init__(*words, address=address, **more)

        world.kind = Cut
        works, rule = host(world)

        def again(work):
            def patient(message):
                for left in (4, 3, 2, 1, 0):
                    try:
                        return work(message)
                    except psycopg.OperationalError:
                        if not left:
                            raise

            return patient

        return [again(work) for work in works] if isinstance(works, list) else again(works), rule

    return make


def outcomes(journal, outcome, effect):
    return {d.key for d in journal._with(f"outcome = '{outcome}'", None) if d.effect[0] == effect}


def bills_killed(world):
    opened, charged = opener(world, "subscription", redo=True), Notes(world.folder / "bank.db")
    bank = lambda name, effect, key: charged.add(f"{key} {effect[1]}", key)  # noqa: E731

    def rule():
        journal = opened()
        assert not catch_up(journal, bank)
        keys, periods = zip(*(line.split() for line in charged.all())) if charged.all() else ((), ())
        assert len(periods) == len(set(periods)), f"a period was charged twice: {periods}"
        assert not outcomes(journal, "called off", "charge") & set(keys), "a charge was called off, and made all the same"
        assert outcomes(journal, "done", "charge") <= set(keys), "a charge is noted as done, and was never made"

    due = lambda message: bill(opened(), "S", int(message.id.split("-")[1]), bank)  # noqa: E731

    def resume(message):
        try:
            opened().tell("S", "subscription", "resume")
        except Unfinished:
            pass  # there is a charge to finish first

    return [due, due, lambda message: cancel(opened(), "S"), resume], rule


def agent_killed(world):
    opened, done = opener(world, "agent", performs={"perform"}), Notes(world.folder / "done.db")

    def work(message):
        return guarded(opened(), "A", 100, 7, 10, lambda action: done.add("done"))

    def confirm(message):
        answer = work(message)
        if answer[0] == "ask_person":
            opened().tell("A", None, f"confirm {answer[1]}")

    def rule():
        journal, times = opened(), len(done.all())
        finished, stuck = len(outcomes(journal, "done", "perform")), len(journal.undone()) + len(journal.overtaken())
        assert finished <= times <= finished + stuck, f"done {times} times, {finished} noted, {stuck} for a person to look at"

    return [work, confirm, confirm, lambda message: stop(opened(), "A")], rule


def subscription_judged(world):
    opened = opener(world, "subscription", redo=True)

    def due(period, charge):
        def bank(name, effect, key):
            charge(effect[1], key=key)
            return True

        bill(opened(), "S", period, bank)

    def resume():
        try:
            opened().tell("S", "subscription", "resume")
        except Unfinished:
            pass  # there is a charge to finish first

    return due, lambda: not cancel(opened(), "S"), resume


def order_judged(world, due):
    opened = opener(world, "order", redo=True)

    def asks(performs, command, source):
        def shop(name, effect, key):
            if effect[0] in ("issue", "send_back"):
                if effect[0] not in performs:
                    raise Unfinished(f"{effect[0]} waits for another worker")
                performs[effect[0]](*effect[2:], key=key)
            return True

        order(opened(), "O", due, command, source, shop)

    def pay(payment, issue):
        asks({"issue": issue}, f"pay {payment.id.split('-')[1]} {payment.amount}", payment.delivery)

    def refund(request, send):
        asks({"send_back": send}, f"refund {request.id.split('-')[1]} {request.amount}", request.delivery)

    def cancels():
        journal = opened()
        try:
            decision = journal.tell("O", f"order {due}", "cancel")
        except Unfinished:
            return False  # there is something to finish first
        journal.finish(decision)
        return decision.effect[0] != "refused"

    return pay, cancels, refund


def agent_judged(world, budget):
    opened = opener(world, "agent", performs={"perform"})

    def run(action, cost, do):
        return guarded(opened(), "A", budget, action, cost, lambda number: do(f"call-{number}"))

    def call(wanted, ask, do):
        if wanted.dangerous:
            answer = run(int(wanted.id.split("-")[1]), wanted.cost, do)
            if answer[0] == "ask_person":
                ask(answer[1:])
            return
        journal = opened()
        if journal.tell("A", journal.start("A", f"agent {budget}"), f"spend {wanted.cost}").effect[0] == "allow":
            do(wanted.id)

    def approve(question, do):
        number, action, cost = question
        opened().tell("A", None, f"confirm {number}")
        run(action, cost, do)

    def stopped():
        stop(opened(), "A")  # what had begun by then may still happen, and the checker knows that

    return call, approve, stopped


def booking_judged(world):
    """One seat. The checker counts parts of a second, and the host only whole ones, so it holds for one more."""
    opened, number = opener(world, "booking"), {"ann": 1, "bob": 2, "eve": 3}
    return (
        lambda who: hold(opened(), ["S"], number[who], 61)[0] != "no",
        lambda who: confirm(opened(), ["S"], number[who]),
        lambda who: release(opened(), ["S"], number[who]),
    )


def seats_killed(world):
    """Order 1 holds two seats, and one of them not for long. It has to get both or none, whoever else wants them."""
    opened, told, seats = opener(world, "booking"), Notes(world.folder / "told.db"), ["A", "B"]
    first, now = opened(), int(world.clock())
    first.tell("A", "booking 600", f"hold 1 {now} {now + 600}")
    first.tell("B", "booking 600", f"hold 1 {now - 570} {now + 30}")
    first.db.close()  # workers are copies of this process, and must not share it

    def has(who):
        journal = opened()
        return [journal.peek(seat, None, f"confirm {who} {2**63}")[0] == "yours" for seat in seats]

    def pays(message):
        told.add(f"1 {confirm(opened(), seats, 1)}")

    def rival(message):
        who = time.time_ns()  # a new order each time
        if hold(opened(), seats, who, 600)[0] == "held" and confirm(opened(), seats, who):
            told.add(f"{who} True")

    def rule():
        answers = [line.split() for line in told.all()]
        happy = {int(who) for who, yes in answers if yes == "True"}
        assert len(happy) <= 1, f"two orders were told that the seats are theirs: {happy}"
        assert all(all(has(who)) for who in happy), "an order was told yes, and hasn't got all of its seats"
        assert ["1", "False"] not in answers or not any(has(1)), "an order was told no, and has a seat"

    return [pays, pays, rival], rule


def stock_judged(world, limit):
    opened, number, out = opener(world, "stock", performs={"given"}), iter(range(1, 1000)), []

    def takes():
        who = next(number)
        if take(opened(), "S", limit, who, 1)[0] != "given":
            return False
        out.append(who)
        return True

    def gives_back():
        give_back(opened(), "S", limit, out.pop(), 1)

    return takes, gives_back


def stock_killed(world):
    """Three orders want one each of two, and return it. Their messages come again and in any order."""
    opened, told = opener(world, "stock", performs={"given"}), Notes(world.folder / "told.db")

    def rule():
        journal = opened()
        out = len(journal.undone("S"))
        asked = [line for line in told.all() if line.startswith("asks")]
        assert out <= min(2, len(asked)), f"{out} are out, and {len(asked)} orders have asked for one each"
        free = [n for n in (1, 2) if journal.peek("S", "stock 2", f"take {n}")[0] == "given"]
        assert len(free) == 2 - out, f"{out} are out, and the core would still give {len(free)}"
        assert "late" not in told.all(), "an order has returned it, and was told afterwards that it has it"

    def comes(message):
        who = int(message.id.split("-")[1]) % 3
        told.add(f"asks {who}", f"asks {who}")
        back = f"back {who}" in told.all()
        if take(opened(), "S", 2, who, 1)[0] == "given" and back:
            told.add("late")

    def goes(message):
        who = int(message.id.split("-")[1]) % 3
        told.add(f"asks {who}", f"asks {who}")
        give_back(opened(), "S", 2, who, 1)
        told.add(f"back {who}")

    return [comes, comes, goes], rule


class Unlocked(Journal):
    """A journal that has lost its lock."""

    def _in_transaction(self, action):
        return action()


def look_further(full):
    """vow-check stops the workers at any line, brings messages again and lets time pass. The last two have to fail."""
    options = {"watch": [example_host, *JOURNALS], "seconds": SECONDS if full else 10}
    killed = options | {"processes": True}
    checks = [
        ("job host", lambda: check_job(job_once(), limit=3, **options)),
        ("job host, by kill -9", lambda: check_rule(job_killed, **killed)),
        ("refund host, by kill -9", lambda: check_rule(refund_killed({"send_back"}), **killed)),
        ("approval host, by kill -9", lambda: check_rule(action_killed, **killed)),
        ("order host, by kill -9", lambda: check_handler(orders_killed, **killed)),
        ("subscription host, by kill -9", lambda: check_rule(bills_killed, **killed)),
        ("agent host, by kill -9", lambda: check_rule(agent_killed, **killed)),
        ("order host, by a proved core", lambda: check_order(order_judged, 5000, **options)),
        ("subscription host, by a proved core", lambda: check_subscription(subscription_judged, **options)),
        ("agent host, by proved cores", lambda: check_agent(agent_judged, **options)),
        ("booking host, by a proved core", lambda: check_booking(booking_judged, hold_for=60, **options)),
        ("booking host with two seats, by kill -9", lambda: check_rule(seats_killed, **killed)),
        ("stock host, by a proved core", lambda: check_limit(stock_judged, 3, **options)),
        ("stock host, by kill -9", lambda: check_rule(stock_killed, **killed)),
    ]
    if POSTGRES:
        checks += [
            ("refund host, by cut connections", lambda: check_rule(cut(refund_killed({"send_back"})), **options)),
            ("approval host, by cut connections", lambda: check_rule(cut(action_killed), **options)),
            ("order host, by cut connections", lambda: check_handler(cut(orders_killed), **options)),
            ("subscription host, by cut connections", lambda: check_rule(cut(bills_killed), **options)),
            ("agent host, by cut connections", lambda: check_rule(cut(agent_killed), **options)),
            ("booking host with two seats, by cut connections", lambda: check_rule(cut(seats_killed), **options)),
            ("stock host, by cut connections", lambda: check_rule(cut(stock_killed), **options)),
        ]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", TooFewRuns)  # a slow machine is no bug, so it is only printed
        for name, check in checks:
            report = check()
            places = "every place" if report.complete else "not yet every place"
            print(f"[ok] vow-check, {name}, {places}: {report}", flush=True)
    for name, check in [
        ("a journal without its lock", lambda: check_job(job_once(Unlocked), limit=3, **options | {"seconds": 120})),
        # With stops in the host only, the runs that go through its places come to the right one, whatever chance brings.
        ("a stuck refund that nobody sees", lambda: check_rule(refund_killed(None), **killed | {"watch": [example_host], "seconds": 120})),
    ]:
        try:
            check()
        except Broken:
            print(f"[ok] vow-check finds {name}", flush=True)
        else:
            raise AssertionError(f"vow-check missed {name}")


def main():
    if sys.argv[1:] not in ([], ["--full"]):
        sys.exit("usage: tests/test_hosts.py [--full]")
    with tempfile.TemporaryDirectory() as name:
        folder = pathlib.Path(name)
        # First, since forking and threads don't mix.
        ends = kill_workers(folder, 60)
        print(f"[ok] job host: workers killed at random, {ends['finished']} jobs done and {ends['give_up']} given up, none started too often")
        race_workers(folder, 40)
        print("[ok] job host: 40 races of four processes, and one worked in each")
        late_worker(folder)
        print("[ok] job host: a late success ends the job")
        interrupted(folder)
        print("[ok] journal: a signal while it waits leaves nothing locked")
        revoked(folder)
        print("[ok] approval host: a revocation calls off what hasn't begun, if the core agrees")
        if POSTGRES:
            only_postgres(folder)
        else:
            older_files(folder)
            print("[ok] journal: files of other versions are refused")
        shared_file(folder)
        print("[ok] journal: two cores in one file, and another version of a core")
        print(f"[ok] refund host: killed at each of {crash_refunds(folder)} points, and the bank is never asked twice")
        print(f"[ok] order host: killed at each of {crash_orders(folder)} points, and no effect is lost or doubled")
        print(f"[ok] approval host: killed at each of {crash_actions(folder)} points, and a person sees what may be half done")
        print(f"[ok] subscription host: killed at each of {crash_bills(folder)} points, and each period is charged once")
        cancelled(folder)
        print("[ok] subscription host: a cancellation calls off what hasn't begun, and nothing is charged again")
        print(f"[ok] agent host: killed at each of {crash_agents(folder)} points, and a person sees what may be half done")
        stopped(folder, 100)
        print("[ok] agent host: 100 races with a stop, and nothing begins after it")
        settled(folder)
        print("[ok] refund host: a person settles a try while a worker is at it, and no money leaves unseen")
        race(folder, 300)
        print("[ok] refund host: 300 races of two workers, and the money left once in each")
        race_orders(folder, 100)
        print("[ok] order host: 100 races with a shop that times out, and each effect is performed once, in order")
        confirmed_each_time(folder)
        print("[ok] refund host: each new try needs its own confirmation")
        older_first(folder)
        print("[ok] order host: older effects first, and a declined one goes to a person", flush=True)
    look_further(sys.argv[1:] == ["--full"])
    if POSTGRES:
        drop_all()


main()
