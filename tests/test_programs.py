#!/usr/bin/env python3
"""Compares the built programs with plain models of the same rules, on random histories.

The promises are proved. This tests the rest: how the programs read text and print it.
"""
import pathlib
import random
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "python"))
from vow_client import Core, CoreError  # noqa: E402

HISTORIES = 30_000
BIG = 2**64 - 1
NOTHING = ("nothing",)


def order(start, commands):
    due = int(start.split()[1])
    paid, cancelled, returned = None, False, 0
    for command in commands:
        name, *numbers = command.split()
        numbers = [int(n) for n in numbers]
        effect = NOTHING
        if name == "cancel":
            cancelled = cancelled or paid is None
        elif name == "pay" and numbers[0] != paid:
            if paid is not None or cancelled or numbers[1] != due:
                effect = ("review", numbers[0])
            else:
                paid = numbers[0]
                effect = ("issue", due)
        elif name == "refund" and paid is not None and 0 < numbers[0] <= due - returned:
            returned += numbers[0]
            effect = ("send_back", numbers[0])
        yield effect


def random_order(r):
    amounts = [0, 1, 5000, BIG]
    due = r.choice(amounts)
    commands = [
        lambda: f"pay {r.randint(1, 3)} {due}",
        lambda: f"pay {r.randint(1, 3)} {r.choice(amounts)}",
        lambda: "cancel",
        lambda: f"refund {r.choice([0, 1, due // 2, due, BIG])}",
    ]
    return f"order {due}", commands


def subscription(_start, commands):
    last, active = -1, True
    for command in commands:
        name, *numbers = command.split()
        effect = NOTHING
        if name != "due":
            active = name == "resume"
        elif active and int(numbers[0]) > last:
            last = int(numbers[0])
            effect = ("charge", last)
        yield effect


def random_subscription(r):
    due = lambda: f"due {r.choice([0, 1, 2, 3, 2**32 - 1])}"  # noqa: E731
    return "subscription", [due, due, lambda: "cancel", lambda: "resume"]


def refund(start, commands):
    kind, price = start.split()
    moves = {
        ("new", "next"): ("asked", ("ask_provider",)),
        ("asked", "next"): ("asked", ("ask_provider",)),
        ("asked", "provider_accepted"): ("accepted", NOTHING),
        ("asked", "provider_refused"): ("new", NOTHING),
        ("accepted", "next"): ("at_bank", ("send_back", int(price))),
        ("at_bank", "next"): ("at_bank", ("check_by_hand",)),
        ("at_bank", "bank_done"): ("closed", NOTHING),
        ("at_bank", "bank_failed"): ("closed", ("check_by_hand",)),
    }
    stage = "new" if kind == "external" else "accepted"
    for command in commands:
        stage, effect = moves.get((stage, command), (stage, NOTHING))
        yield effect


def random_refund(r):
    answers = ["provider_accepted", "provider_refused", "bank_done", "bank_failed"]
    return f"{r.choice(['external', 'own'])} {r.choice([0, 1, 5000, BIG])}", [lambda: "next", lambda: r.choice(answers)]


# Each of these has to be refused as a whole. None may be read as some other command.
MALFORMED = {
    "order": [
        ("order", []), ("order x", []), ("order -1", []), (f"order {BIG + 1}", []), ("order 5 5", []),
        ("order 5", ["pay 1"]), ("order 5", ["pay 1 5 junk"]), ("order 5", ["refund 5 junk"]), ("order 5", ["refund"]),
        ("order 5", ["refund -1"]), ("order 5", ["cancel "]), ("order 5", ["cancel 1"]), ("order 5", ["order 1"]),
    ],
    "subscription": [("subscription 1", []), ("subscription", ["due"]), ("subscription", [f"due {2**32}"]), ("subscription", ["subscription"])],
    "refund": [("own", []), ("external x", []), ("own 5", ["next 1"]), ("own 5", ["Next"]), ("own 5", ["own 1"])],
}


def main():
    r = random.Random(int(sys.argv[1]) if len(sys.argv) > 1 else 1)
    for name, model, make in (
        ("order", order, random_order),
        ("subscription", subscription, random_subscription),
        ("refund", refund, random_refund),
    ):
        core, asked = Core(name), []
        for _ in range(HISTORIES):
            start, commands = make(r)
            asked.append((start, [r.choice(commands)() for _ in range(r.randint(0, 12))]))
        for question, answer in zip(asked, core.decide_many(asked)):
            expected = list(model(*question))
            if answer != expected:
                sys.exit(f"{name}: {question} gave {answer}, and the model says {expected}")
        for start, commands in MALFORMED[name]:
            try:
                answer = core.decide_many([(start, commands)])
            except CoreError:
                continue
            sys.exit(f"{name} took {start!r} {commands!r}, and gave {answer}")
        print(f"[ok] {name}: {HISTORIES} random histories, {len(MALFORMED[name])} malformed ones")


main()
