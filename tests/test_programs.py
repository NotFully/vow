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

HISTORIES = 20_000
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


def coupon(start, commands):
    left = int(start.split()[1])
    for _ in commands:
        yield ("discount",) if left else ("used_up",)
        left = max(left - 1, 0)


def random_coupon(r):
    return f"coupon {r.choice([0, 1, 3, 2**32 - 1])}", [lambda: "use"]


def booking(_start, commands):
    owner, end = None, None  # end is None once it is booked
    for command in commands:
        name, who, *times = command.split()
        who, times = int(who), [int(t) for t in times]
        if name == "hold":
            now, until = times
            free = owner is None or end is not None and end <= now
            if until <= now:
                yield ("refused",)
            elif owner == who and end is None:
                yield ("repeat",)
            elif owner == who or free:
                end = max(until, end) if owner == who else until
                owner = who
                yield ("holds", who, end)
            else:
                yield ("busy",)
        elif owner != who:
            yield ("refused",)
        elif name == "release":
            owner = end = None
            yield ("freed",)
        elif end is None:
            yield ("repeat",)
        elif times[0] < end:
            end = None
            yield ("booked", who)
        else:
            yield ("refused",)


def random_booking(r):
    who = lambda: r.choice(people)  # noqa: E731
    people, base = alike(r, 2**64)[:3], r.choice([0, r.randrange(2**63), BIG - 20])
    time = lambda: min(base + r.randint(0, 20), BIG)  # noqa: E731
    return "booking", [
        lambda: f"hold {who()} {time()} {time()}",
        lambda: f"hold {who()} {base} {time()}",
        lambda: f"confirm {who()} {time()}",
        lambda: f"release {who()}",
    ]


def stock(start, commands):
    capacity = int(start.split()[1])
    out = 0
    for command in commands:
        name, number = command.split()
        number = int(number)
        if number == 0 or name == "return" and number > out:
            yield ("refused",)
        elif name == "return":
            out -= number
            yield ("returned", number)
        elif out + number > capacity:
            yield ("not_enough",)
        else:
            out += number
            yield ("given", number)


def random_stock(r):
    capacity = r.choice([0, 10, BIG, r.randrange(BIG)])
    number = lambda: r.choice([0, 1, 3, capacity // 2, capacity // 3, capacity, BIG])  # noqa: E731
    return f"stock {capacity}", [lambda: f"take {number()}", lambda: f"return {number()}"]


def approval(_start, commands):
    approved = False
    for command in commands:
        if command == "run":
            yield ("execute",) if approved else ("refused",)
            approved = False
        else:
            approved = command == "approve"
            yield ("approved",) if approved else ("revoked",)


def random_approval(r):
    return "approval", [lambda: "run", lambda: "approve", lambda: "revoke"]


def job(start, commands):
    limit = int(start.split()[1])
    tries, running, end = 0, False, None
    for command in commands:
        if command == "next":
            if not end and not running and tries == limit:
                end = "give_up"
            if end or running:
                yield (end or "busy",)
            else:
                tries, running = tries + 1, True
                yield ("run", tries)
        elif not running or int(command.split()[1]) != tries:
            yield ("stale",)
        else:
            running = False
            end = "finished" if command.startswith("done") else "give_up" if tries == limit else None
            yield (end or "retry",)


def random_job(r):
    number = lambda: r.choice([1, 1, 2, 2, 3, 257, 2**32 + 1])  # noqa: E731
    return f"job {r.choice([0, 1, 3, BIG])}", [
        lambda: "next",
        lambda: "next",
        lambda: f"failed {number()}",
        lambda: f"failed {number()}",
        lambda: f"done {number()}",
    ]


def agent(start, commands):
    left, stopped, allowed = int(start.split()[1]), False, None
    for command in commands:
        name, *numbers = command.split()
        stopped = stopped or name == "stop"
        if stopped:
            yield ("stopped",)
        elif name == "confirm":
            allowed = int(numbers[0])
            yield ("confirmed", allowed)
        elif name == "act":
            wanted = int(numbers[0])
            yield ("perform" if wanted == allowed else "ask_person", wanted)
            allowed = None if wanted == allowed else allowed
        elif int(numbers[0]) > left:
            yield ("over_budget",)
        else:
            left -= int(numbers[0])
            yield ("allow", int(numbers[0]))


def random_agent(r):
    budget, actions = r.choice([0, 100, BIG]), [0, *alike(r, 2**64)[:2]]
    commands = [
        lambda: f"spend {r.choice([0, 1, budget // 2, budget // 3, BIG])}",
        lambda: f"act {r.choice(actions)}",
        lambda: f"confirm {r.choice(actions)}",
    ]
    return f"agent {budget}", commands * 4 + [lambda: "stop"]


# Each of these has to be refused as a whole. None may be read as some other command.
MALFORMED = {
    "order": [
        ("order", []), ("order x", []), ("order -1", []), (f"order {BIG + 1}", []), ("order 5 5", []),
        ("order 5", ["pay 1"]), ("order 5", ["pay 1 5 junk"]), ("order 5", ["refund 1 5 junk"]), ("order 5", ["refund 1"]),
        ("order 5", ["refund 1 -1"]), ("order 5", ["cancel "]), ("order 5", ["cancel 1"]), ("order 5", ["order 1"]),
    ],
    "subscription": [("subscription 1", []), ("subscription", ["due"]), ("subscription", [f"due {2**32}"]), ("subscription", ["subscription"])],
    "coupon": [("coupon", []), (f"coupon {2**32}", []), ("coupon 1", ["use 1"])],
    "booking": [("booking 1", []), ("booking", ["hold 1 2"]), ("booking", ["hold 1 2 3 4"]), ("booking", ["confirm 1"]), ("booking", ["release"])],
    "stock": [("stock", []), ("stock 1", ["take"]), ("stock 1", ["return -1"]), ("stock 1", ["take 1 1"])],
    "approval": [("approval 1", []), ("approval", ["approve 1"]), ("approval", ["Run"])],
    "job": [("job", []), ("job 1", ["next 1"]), ("job 1", ["done"]), ("job 1", ["failed 1 1"])],
    "agent": [("agent", []), ("agent 1", ["spend"]), ("agent 1", ["act x"]), ("agent 1", ["stop now"])],
    "refund": [("own", []), ("external x", []), ("own 5", ["next 1"]), ("own 5", ["Next"]), ("own 5", ["own 1"]), ("own 5", ["not_sent"]), ("own 5", ["not_sent 1 1"])],
}


# So that the random histories can't quietly stop reaching some part of a program.
EFFECTS = {
    "order": ["issue", "send_back", "review", "cancelled", "repeat", "refused"],
    "subscription": ["charge", "past", "inactive", "cancelled", "resumed"],
    "coupon": ["discount", "used_up"],
    "booking": ["holds", "busy", "booked", "repeat", "refused", "freed"],
    "stock": ["given", "not_enough", "returned", "refused"],
    "approval": ["approved", "revoked", "execute", "refused"],
    "job": ["run", "busy", "finished", "retry", "give_up", "stale"],
    "agent": ["allow", "perform", "ask_person", "confirmed", "over_budget", "stopped"],
    "refund": ["ask_provider", "send_back", "check_by_hand", "go_on", "refused", "done"],
}


def main():
    r = random.Random(int(sys.argv[1]) if len(sys.argv) > 1 else 1)
    for name, model, make in (
        ("coupon", coupon, random_coupon),
        ("booking", booking, random_booking),
        ("stock", stock, random_stock),
        ("approval", approval, random_approval),
        ("job", job, random_job),
        ("agent", agent, random_agent),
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
