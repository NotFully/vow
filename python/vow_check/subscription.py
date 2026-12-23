"""Checks code that charges for a subscription."""
import inspect

from .book import Book
from .checks import NOTHING, Crash, begin, explore, happens, then, turns


def check_subscription(make, *, runs=2000, seconds=10, seed=None, watch=None, workers=3):
    """Checks that no period is charged twice, and that nothing is charged once it was cancelled.

    `make(world)` sets up storage with one subscription and returns `(due, cancel)`, or `(due, cancel, resume)`. If it
    can't be cancelled, return only `due`.

    - `due(period, charge)`: the scheduler says that this period has begun. Periods are the numbers 1, 2, 3 and so on.
      It may say so again, also while the first worker is at it, and late, after the next one.
    - `cancel()`: the customer wants no more of it. It returns `False` if that didn't work, and the customer is told so.
    - `resume()`: the customer wants it again.

    Your code calls `charge(period)` or `charge(period, key=...)` where it would take the money. All may be `async`.

    `charge` may raise `WorkFailed`: no money was taken. Or it raises `TimeoutError`: it may have been taken. It takes
    nothing twice for the same `key`.

    A `due` that had begun when `cancel` came to its end may still charge. One that begins later may not.
    """
    __tracebackhide__ = True  # pytest shows the story, and not our code
    return explore(lambda: None, make, _drive, runs, seconds, seed, watch, workers, act="called `charge`")


def _drive(run):
    explorer, r, count = run.explorer, run.random, [0]
    code = run.code if isinstance(run.code, tuple) else (run.code,)
    if not 1 <= len(code) <= 3 or not all(map(callable, code)):
        raise TypeError("`make` has to return due, (due, cancel) or (due, cancel, resume)")
    due, cancel, resume = (*code, None, None)[:3]
    books, keys, told, late = {}, {}, [], []  # `late` are the periods that the scheduler forgot to tell
    off, resumes = [False], []

    def takes(worker, mine, period, key):
        def effect():
            # Each period has a history of its own, since one that is charged late, after the next, is no mistake here.
            # The core hears of a cancellation when somebody charges who began after it.
            if period not in books:
                books[period] = Book("subscription", "subscription")
                run.books.append(books[period])
            book = books[period]
            explorer.note(worker, f"charges for period {period}")
            if not mine.may:
                book.tell("cancel")
            answer = book.tell(f"due {period}")[0]
            if answer != "charge" and not run.broken:
                run.book = book
                run.broken = (f"Period {period} was charged twice" if answer == "past" else
                              f"Period {period} was charged after the subscription had been cancelled")

        happens(run, worker, keys, key, f"period {period}", f"tries to charge for period {period}", effect)

    def charging(period):
        def action(mine):
            charged = []

            def charge(period, key=None):
                worker = explorer.calling(mine)
                if worker.dead:
                    raise Crash
                if isinstance(period, bool) or not isinstance(period, int) or not 0 <= period < 2**32:
                    raise ValueError(f"charge() takes the number of a period, and not {period!r}")
                worker.pause()
                takes(worker, mine, period, key)
                charged.append(period)
                worker.pause()
                return NOTHING

            async def async_charge(period, key=None):
                charge(period, key)

            def ended(_result):
                run.completed += bool(charged)

            return then(due(period, async_charge if inspect.iscoroutinefunction(due) else charge), ended)

        return action

    def tells():
        luck = r.random()
        if told and luck < 0.5:
            period, how = r.choice(told), " again"
        elif late and luck < 0.7:
            period, how = late.pop(), ", late"
        else:
            period, how = max(told, default=0) + 1, ""
            if r.random() < 0.15:
                late.append(period)
                period += 1
        told.append(period)
        worker = begin(run, charging(period))
        worker.may = not off[0]
        explorer.note(worker, f"is told that period {period} has begun{how}")

    def cancels():
        before = len(resumes)
        # If somebody resumes it at the same time, nobody can tell which of the two came first.
        clear = not any(worker in explorer.live for worker in resumes)

        def answered(says):
            with explorer.lock:
                works = says is None or bool(says)
                explorer.note(worker, "has cancelled it" if works else "is told that it can't be cancelled")
                if works and clear and len(resumes) == before:
                    off[0] = True

        worker = begin(run, lambda _worker: then(cancel(), answered))
        explorer.note(worker, "comes to cancel it")

    def resumed():
        worker = begin(run, lambda _worker: then(resume(), lambda _says: None))
        with explorer.lock:  # from here on it may be charged again, even if this worker dies on the way
            resumes.append(worker)
            off[0] = False
            for other in explorer.live:
                other.may = True
        explorer.note(worker, "comes to resume it")

    def one_comes():
        if count[0] >= 12:
            return False
        count[0] += 1
        luck = r.random()
        if cancel and told and luck < 0.2:
            cancels()
        elif resume and told and luck < (0.45 if off[0] else 0.23):
            resumed()
        else:
            tells()
        return True

    if run.plan:  # so that something was charged, or it was cancelled, before somebody is stopped
        explorer.stops = 0
        for step in r.choice([[], [tells], [tells], [tells, cancels], [cancels]]):
            if step is tells or cancel:
                step()
                explorer.finish()
    turns(run, r.randint(4, 80), one_comes, passes=(1, 600, 90000))
