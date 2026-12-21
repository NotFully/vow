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


def order(start, commands):
    due = int(start.split()[1])
    paid, cancelled, returned, refunds = None, False, 0, 0
    for command in commands:
        name, *numbers = command.split()
        numbers = [int(n) for n in numbers]
        if name == "cancel":
            effect = "refused" if paid is not None else "repeat" if cancelled else "cancelled"
            cancelled = cancelled or paid is None
            yield (effect,)
        elif name == "pay":
            if paid == numbers[0]:
                yield ("repeat",)
            elif paid is not None or cancelled or numbers[1] != due:
                yield ("review", numbers[0])
            else:
                paid = numbers[0]
                yield ("issue",)
        elif paid is not None and numbers[0] <= refunds:
            yield ("repeat",)
        elif paid is None or numbers[0] != refunds + 1 or not 0 < numbers[1] <= due - returned:
            yield ("refused",)
        else:
            refunds += 1
            returned += numbers[1]
            yield ("send_back", refunds, numbers[1])


def alike(r, top):
    """Numbers that a program would mix up if it kept only some of their bits."""
    number = r.randrange(top)
    return [number, *((number + 2**bits) % top for bits in (8, 16, 31, 32, 63) if 2**bits < top)]


def random_order(r):
    amounts = [0, 1, 5000, BIG, r.randrange(BIG)]
    due, ids = r.choice(amounts), alike(r, 2**64)
    commands = [
        lambda: f"pay {r.choice(ids)} {due}",
        lambda: f"pay {r.choice(ids)} {r.choice([*amounts, *alike(r, 2**64)])}",
        lambda: "cancel",
        lambda: f"refund {r.randint(0, 4)} {r.choice([0, 1, due // 2, due // 3, due, BIG])}",
        lambda: f"refund {r.randint(1, 3)} {due // 4}",
    ]
    return f"order {due}", commands


def subscription(_start, commands):
    last, active = -1, True
    for command in commands:
        name, *numbers = command.split()
        if name != "due":
            active = name == "resume"
            yield ("resumed" if active else "cancelled",)
        elif not active:
            yield ("inactive",)
        elif int(numbers[0]) <= last:
            yield ("past",)
        else:
            last = int(numbers[0])
            yield ("charge", last)


def random_subscription(r):
    periods = [0, 1, 2, 3, 2**32 - 1, *alike(r, 2**32)]
    due = lambda: f"due {r.choice(periods)}"  # noqa: E731
    return "subscription", [due, due, lambda: "cancel", lambda: "resume"]


def refund(start, commands):
    kind, price = start.split()
    moves = {
        ("new", "next"): ("asked", "ask_provider"),
        ("asked", "next"): ("asked", "ask_provider"),
        ("asked", "provider_accepted"): ("accepted", "go_on"),
        ("asked", "provider_refused"): ("new", "refused"),
        ("accepted", "next"): ("at_bank", "send_back"),
        ("accepted", "bank_done"): ("at_bank", "check_by_hand"),
        ("at_bank", "next"): ("at_bank", "check_by_hand"),
        ("at_bank", "bank_failed"): ("at_bank", "check_by_hand"),
        ("at_bank", "bank_done"): ("done", "done"),
    }
    stage, tries = "new" if kind == "external" else "accepted", 0
    for command in commands:
        if stage == "at_bank" and command.startswith("not_sent"):
            confirmed = int(command.split()[1]) == tries
            stage, effect = ("accepted", "go_on") if confirmed else (stage, "check_by_hand")
        else:
            stage, effect = moves.get((stage, command), (stage, "done" if stage == "done" else "go_on"))
        tries += effect == "send_back"
        yield {"send_back": (effect, tries, int(price)), "check_by_hand": (effect, tries)}.get(effect, (effect,))


def random_refund(r):
    answers = ["provider_accepted", "provider_accepted", "provider_refused", "bank_done", "bank_failed"]
    price = r.choice([0, 1, 5000, BIG, r.randrange(BIG)])
    return f"{r.choice(['external', 'own'])} {price}", [
        lambda: "next",
        lambda: r.choice(answers),
        lambda: f"not_sent {r.choice([1, 1, 1, 2, 2, 3, 257, 2**32 + 1])}",
    ]


# Each of these has to be refused as a whole. None may be read as some other command.
MALFORMED = {
    "order": [
        ("order", []), ("order x", []), ("order -1", []), (f"order {BIG + 1}", []), ("order 5 5", []),
        ("order 5", ["pay 1"]), ("order 5", ["pay 1 5 junk"]), ("order 5", ["refund 1 5 junk"]), ("order 5", ["refund 1"]),
        ("order 5", ["refund 1 -1"]), ("order 5", ["cancel "]), ("order 5", ["cancel 1"]), ("order 5", ["order 1"]),
    ],
    "subscription": [("subscription 1", []), ("subscription", ["due"]), ("subscription", [f"due {2**32}"]), ("subscription", ["subscription"])],
    "refund": [("own", []), ("external x", []), ("own 5", ["next 1"]), ("own 5", ["Next"]), ("own 5", ["own 1"]), ("own 5", ["not_sent"]), ("own 5", ["not_sent 1 1"])],
}


# So that the random histories can't quietly stop reaching some part of a program.
EFFECTS = {
    "order": ["issue", "send_back", "review", "cancelled", "repeat", "refused"],
    "subscription": ["charge", "past", "inactive", "cancelled", "resumed"],
    "refund": ["ask_provider", "send_back", "check_by_hand", "go_on", "refused", "done"],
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
        answers = core.decide_many(asked)
        for question, answer in zip(asked, answers):
            expected = list(model(*question))
            if answer != expected:
                sys.exit(f"{name}: {question} gave {answer}, and the model says {expected}")
        missing = set(EFFECTS[name]) - {effect[0] for answer in answers for effect in answer}
        if missing:
            sys.exit(f"{name}: no history led to {missing}")
        for start, commands in MALFORMED[name]:
            try:
                answer = core.decide_many([(start, commands)])
            except CoreError:
                continue
            sys.exit(f"{name} took {start!r} {commands!r}, and gave {answer}")
        print(f"[ok] {name}: {HISTORIES} random histories, {len(MALFORMED[name])} malformed ones")


main()
