#!/usr/bin/env python3
"""Kills the example hosts at every point, races them and lets the other side fail, and counts the money."""
import collections
import pathlib
import random
import sys
import tempfile
import threading
import time

sys.dont_write_bytecode = True
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "python"))
from example_host import catch_up, order, refund  # noqa: E402
from vow_client import Core  # noqa: E402
from vow_journal import Journal, Unfinished  # noqa: E402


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


class Fragile(Journal):
    def __init__(self, path, core, redo, fuse):
        super().__init__(path, core, redo)
        self.fuse = fuse

    def tell(self, *words):
        self.fuse()
        decision = super().tell(*words)
        self.fuse()
        return decision

    def finish(self, *words):
        self.fuse()
        super().finish(*words)
        self.fuse()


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
                result = refund(Fragile(path, Core("refund"), False, fuse), "T", 5000, provider, bank)
            except Crash:
                crashed = True
        assert len(sent) <= 1, (n, sent)
        assert result == ("done",) and sent or result == ("check_by_hand", 1), (n, result, sent)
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


def confirm(folder):
    """The bank declines. Each confirmation by a person allows one more try, however often they click."""
    journal, sent = Journal(folder / "confirm.db", Core("refund"), False), []
    answers = iter([False, False, True])

    def bank(ticket, amount):
        sent.append(amount)
        return next(answers)

    def again():
        return refund(journal, "T", 5000, lambda ticket: True, bank), len(sent)

    def click(number):
        return journal.tell("T", "external 5000", f"not_sent {number}").effect[0]

    assert [again(), again()] == [(("check_by_hand", 1), 1)] * 2
    assert [click(1), click(1)] == ["go_on", "go_on"]
    assert again() == (("check_by_hand", 2), 2)
    assert [click(1), again()] == ["check_by_hand", (("check_by_hand", 2), 2)]  # a late second click
    assert [click(2), again(), again()] == ["go_on", (("done",), 3), (("done",), 3)]
    assert catch_up(journal, None) == set() and len(sent) == 3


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
    assert [d.process for d in journal.with_outcome("declined")] == ["O"] and not journal.undone()
    for start, command, source in [("order 6000", "cancel", "c"), ("order 5000", "cancel", "a")]:
        try:
            journal.tell("O", start, command, source)
            raise AssertionError
        except ValueError:
            pass


def main():
    with tempfile.TemporaryDirectory() as name:
        folder = pathlib.Path(name)
        print(f"[ok] refund host: killed at each of {crash_refunds(folder)} points, and the bank is never asked twice")
        print(f"[ok] order host: killed at each of {crash_orders(folder)} points, and no effect is lost or doubled")
        race(folder, 300)
        print("[ok] refund host: 300 races of two workers, and the money left once in each")
        race_orders(folder, 100)
        print("[ok] order host: 100 races with a shop that times out, and each effect is performed once, in order")
        confirm(folder)
        print("[ok] refund host: each new try needs its own confirmation")
        older_first(folder)
        print("[ok] order host: older effects first, and a declined one goes to a person")


main()
