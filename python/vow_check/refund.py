"""Checks code that pays money back."""
import collections
import inspect

from .book import Book
from .checks import NOTHING, Crash, Silence, WorkFailed, begin, explore, then, turns

Request = collections.namedtuple("Request", "id amount delivery")


def check_refund(make, paid=100, *, runs=2000, seconds=10, seed=None, watch=None, workers=3):
    """Checks that no more goes back than was paid, and for each request no more than it asks for.

    `make(world, paid)` sets up storage with one payment and returns `refund(request, send)`, your code that handles
    one request for money back. It calls `send(amount)` or `send(amount, key=...)` where it would ask the bank.
    Both may be `async`. Amounts are whole numbers, such as cents.

    A request has an `id` and an `amount`, and may come again, also while the first worker is at it. All requests
    together may ask for more than was paid.

    The bank may refuse, and `send` raises `WorkFailed`: no money went. It may also say nothing, and `send` raises
    `TimeoutError`: the money may have gone. It sends nothing twice for the same `key`.
    What your code sends counts for the request at hand, so it can't send what other requests still wait for.
    """
    __tracebackhide__ = True  # pytest shows the story, and not our code
    if not isinstance(paid, int) or not 1 <= paid < 2**63:
        raise ValueError("`paid` is a whole number from 1, such as cents")
    return explore(
        lambda: Book("stock", f"stock {paid}"), lambda world: make(world, paid), lambda run: _drive(run, paid),
        runs, seconds, seed, watch, workers, act="called `send`",
    )


def _drive(run, paid):
    explorer, r, seen, count = run.explorer, run.random, [], [0]
    books, went, keys, total = {}, collections.Counter(), {}, [0]

    def moves(worker, request, amount, key):
        """The bank's side. Its answer is there before anybody else gets to ask."""
        luck = worker.random.random()
        with explorer.lock:
            if luck < 0.1 and (key is None or key not in keys):  # what has gone can't be refused any more
                explorer.note(worker, f"asks the bank for {amount}, and it refuses")
                raise WorkFailed("the bank refused, and no money went")
            if key is not None and key in keys:
                if keys[key] != amount:
                    raise ValueError(f"the bank knows the key {key!r} with another amount: {keys[key]}, and now {amount}")
                explorer.note(worker, f"asks the bank again with the key {key!r}, and nothing more goes")
            elif luck < 0.15:
                explorer.note(worker, f"asks the bank for {amount}, which hears nothing and says nothing")
                raise Silence("the bank said nothing in time")
            else:
                if key is not None:
                    keys[key] = amount
                went[request.id] += amount
                total[0] += amount
                run.acts += 1
                explorer.note(worker, f"has the bank send {amount} for {request.id}")
                for_all, for_it = run.tell(f"take {amount}"), books[request.id].tell(f"take {amount}")
                if for_it[0] != "given":
                    run.book = books[request.id]
                    run.broken = f"{went[request.id]} went back for {request.id}, which asked for {request.amount}"
                elif for_all[0] != "given":
                    run.broken = f"{total[0]} went back, and only {paid} was paid"
            if luck > 0.85:
                explorer.note(worker, "hears nothing from the bank")
                raise Silence("the bank said nothing in time")

    def handling(request):
        def action(mine):
            def send(amount, key=None):
                worker = explorer.calling(mine)
                if worker.dead:
                    raise Crash
                if isinstance(amount, bool) or amount != int(amount) or amount <= 0:
                    raise ValueError(f"send() takes a whole amount above zero, and not {amount!r}")
                worker.pause()
                moves(worker, worker.request, int(amount), key)
                worker.pause()
                return NOTHING

            async def async_send(amount, key=None):
                send(amount, key)

            def ended(_result):
                run.completed += went[request.id] > 0

            mine.request = request
            return then(run.code(request, async_send if inspect.iscoroutinefunction(run.code) else send), ended)

        return action

    def deliver():
        if count[0] >= 8:
            return False
        count[0] += 1
        again = bool(seen) and r.random() < 0.6
        if again:
            name, amount = r.choice(seen)
        else:
            name, amount = f"request-{len(seen) + 1}", r.choice([paid, max(paid // 2, 1), max(paid * 2 // 3, 1), max(paid // 5, 1)])
            seen.append((name, amount))
            books[name] = Book("stock", f"stock {amount}")
            run.books.append(books[name])
        worker = begin(run, handling(Request(name, amount, f"delivery-{count[0]}")))
        explorer.note(worker, f"gets {name}{' again' if again else ''}, for {amount}")
        return True

    turns(run, r.randint(3, 60), deliver, passes=(1, 600, 90000))
