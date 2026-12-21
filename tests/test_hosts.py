#!/usr/bin/env python3
"""Kills the example hosts at every point and races them, and counts the money."""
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
from vow_journal import Journal  # noqa: E402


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
    def __init__(self, path, core, fuse):
        super().__init__(path, core)
        self.fuse = fuse

    def tell(self, *words):
        self.fuse()
        decision = super().tell(*words)
        self.fuse()
        return decision

    def done(self, decision):
        self.fuse()
        super().done(decision)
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
                result = refund(Fragile(path, Core("refund"), fuse), "T", 5000, provider, bank)
            except Crash:
                crashed = True
        assert len(sent) <= 1, (n, sent)
        assert result == "done" and sent or result == "check_by_hand", (n, result, sent)
        if not crashed:
            assert result == "done"
            return points
        points += 1


def crash_orders(folder):
    for n in range(1, 100):
        fuse, calls = Fuse(n), []

        def shop(name, effect, idempotency_key):
            fuse()
            calls.append((idempotency_key, effect))
            fuse()

        path, crashed = folder / f"order{n}.db", False
        # The bank sends each webhook until the host has answered.
        for command, key in [("pay 7 5000", "a"), ("pay 7 5000", "b"), ("refund 1 2000", "c"), ("refund 1 2000", "d")]:
            while True:
                try:
                    journal = Fragile(path, Core("order"), fuse)
                    catch_up(journal, shop)
                    order(journal, "O", 5000, command, key, shop)
                    break
                except Crash:
                    crashed = True
        catch_up(Journal(path, Core("order")), shop)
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
            journal = Journal(folder / "race.db", Core("refund"))
            gate.wait()
            time.sleep(random.random() / 500)
            results.append(refund(journal, f"T{i}", 5000, lambda ticket: True, bank))

        workers = [threading.Thread(target=work) for _ in range(2)]
        [worker.start() for worker in workers]
        [worker.join() for worker in workers]
        assert len(sent) == 1 and len(results) == 2 and "done" in results, (sent, results)


def retry(folder):
    """The bank declines. Only a person's word allows one more try."""
    journal, sent = Journal(folder / "retry.db", Core("refund")), []
    answers = iter([False, True])

    def bank(ticket, amount):
        sent.append(amount)
        return next(answers)

    again = lambda: refund(journal, "T", 5000, lambda ticket: True, bank)  # noqa: E731
    assert [again(), again(), len(sent)] == ["check_by_hand", "check_by_hand", 1]
    journal.tell("T", "external 5000", "not_sent")
    assert [again(), again(), len(sent)] == ["done", "done", 2]


def main():
    with tempfile.TemporaryDirectory() as name:
        folder = pathlib.Path(name)
        print(f"[ok] refund host: killed at each of {crash_refunds(folder)} points, and the bank is never asked twice")
        print(f"[ok] order host: killed at each of {crash_orders(folder)} points, and no effect is lost or doubled")
        race(folder, 300)
        print("[ok] refund host: 300 races of two workers, and the money left once in each")
        retry(folder)
        print("[ok] refund host: a declined refund waits for a person")


main()
