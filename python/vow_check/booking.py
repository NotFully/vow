"""Checks code that lets one customer at a time have something."""
from .book import Seat
from .checks import begin, explore, then, turns


def check_booking(make, *, hold_for=None, runs=2000, seconds=10, seed=None, watch=None, workers=3):
    """Checks that two customers are never told that the same thing is theirs: a seat, a table, a username.

    `make(world)` sets up storage with one free thing. It returns `book(who)`, which says yes with something true.
    Or it returns `(book, cancel)`, if a booking can be given up.

    With `hold_for` seconds, customers first hold it for so long and then confirm. Then `make` returns
    `(hold, confirm)` or `(hold, confirm, cancel)`, and all of them take `who`. Let your code use `world.clock`.

    Each customer waits for an answer before asking for anything else. Any of them may be `async`. `who` is a text such as "ann".
    """
    __tracebackhide__ = True  # pytest shows the story, and not our code
    if hold_for is not None and not hold_for > 0:
        raise ValueError("`hold_for` is a number of seconds above zero")
    seats = []

    def new_book():
        seats.append(Seat())
        return seats[-1].book

    return explore(
        new_book, make, lambda run: _drive(run, seats[-1], hold_for), runs, seconds, seed, watch, workers, act="said yes",
    )


def _drive(run, seat, hold_for):
    explorer, r, world, busy, count, holder = run.explorer, run.random, run.world, {}, [0], [None]
    requests = {}  # when each customer asked to hold it, and when that was surely over
    parts = run.code if isinstance(run.code, tuple) else (run.code,)
    if not (len(parts) in (2, 3) if hold_for else len(parts) in (1, 2)):
        expected = "(hold, confirm) or (hold, confirm, cancel)" if hold_for else "book or (book, cancel)"
        raise TypeError(f"`make` has to return {expected}")
    first, confirm, cancel = (*parts, None)[:3] if hold_for else (parts[0], None, (*parts, None)[1])

    def asking(who, ask, holds):
        def action(worker):
            asked, before = world.now, requests.setdefault(who, [])
            for request in before:
                request[1] = request[1] or asked  # it died without an answer, but its hold may be there
            if holds:
                before.append([asked, None])

            def answered(yes):
                run.completed += 1
                with explorer.lock:
                    if holds:
                        before[-1][1] = world.now
                    if not yes:
                        if holds:
                            before.pop()
                        return explorer.note(worker, "is told no")
                    run.acts += 1
                    holder[0] = who, holds
                    explorer.note(worker, f"is told yes, for {who}")
                    if holds:  # it may still be an older hold, which ends sooner
                        until = min(start + hold_for for start, end in before if end + hold_for > asked)
                    other = seat.held(who, world.now, until) if holds else seat.confirmed(who, world.now)
                    if other:
                        run.broken = run.broken or f"{who} was told yes while it is {other}'s"

            return then(ask(who), answered)

        return action

    def cancelling(who):
        def action(worker):
            with explorer.lock:  # from here on others may get it, even if this worker dies on the way
                seat.cancelled(who)
                run.returns += 1

            def ended(_result):
                run.returned += 1
                requests.pop(who, None)

            return then(cancel(who), ended)

        return action

    def one_asks():
        # Each customer waits for an answer before asking anything else. Otherwise nobody could say what came first.
        free = [who for who in ("ann", "bob", "eve") if busy.get(who) not in explorer.live]
        if count[0] >= 14 or not free:
            return False
        count[0] += 1
        who, kinds = r.choice(free), ["ask"] * 3 + ["confirm"] * bool(confirm) + ["cancel"] * bool(cancel)
        kind = r.choice(kinds)
        if holder[0] and holder[0][0] in free and r.random() < (0.7 if run.plan else 0.3):  # the one who has it has something to do
            who, unsure = holder[0]
            kind = "confirm" if unsure else "cancel" if cancel else kind
        if kind == "cancel":
            action, text = cancelling(who), "cancels"
        elif kind == "confirm":
            action, text = asking(who, confirm, False), "confirms"
        else:
            action, text = asking(who, first, bool(hold_for)), "asks to hold it" if hold_for else "asks for it"
        busy[who] = worker = begin(run, action)
        explorer.note(worker, f"works for {who}, who {text}")
        return True

    turns(run, r.randint(4, 90), one_asks, passes=(hold_for / 2, hold_for, 2 * hold_for) if hold_for else ())
