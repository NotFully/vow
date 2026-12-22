"""Checks a handler without any rule: whatever goes wrong on the way, the end has to be one that a calm run gives."""
import copy
import itertools
import sqlite3

from .checks import Message, asked, begin, explore, named, new_world, parts, then, turns
from .explore import Explorer, Hung

AGAIN = (7200, 7200, 21600)  # what failed comes again after so many seconds
DAY = 23 * 3600  # code may forget after a day what it has seen, so a longer run says nothing
GAPS = (0, 60, 3600, 90000)  # between the messages of a calm run, if time matters to the code
MOST = 300  # calm runs at the times of one run


def check_handler(make, *, crashes=True, repeats=True, runs=2000, seconds=10, seed=None, watch=None, workers=3,
                  processes=False):
    """Checks that crashes, repeats and races leave the same end as no trouble at all. You write no rule.

    `make(world)` sets up empty storage and returns `(actions, state)`. An action is a function that takes a `message`
    with an `id`, or `actions` is a list of them. `state()` returns what your storage holds, as plain data that `==`
    can compare: sorted rows, without times, random ids and ids that the database counts up.

    A few messages come at once and twice, and workers die. A message whose worker died, raised an error or returned
    `False` comes again later, and any other answer means that it is done. In the end `state()` has to be what it is after the same messages came one at a time, each
    once, in any order.

    With `repeats=False` each message comes only once, like a request to a web page. One that died, raised or returned
    `False` must have done all or nothing. Pass `crashes=False` as well to look at races only.

    With `processes=True` each worker is a process of its own, and dies by a real `kill -9`.

    There is no proved core here: calm runs of your own code are the judge, so what it does wrong in calm stays unseen.
    """
    __tracebackhide__ = True  # pytest shows the story, and not our code
    calm = _Calm(make, repeats, processes)
    report = explore(
        lambda: None, make, lambda run: _drive(run, calm, crashes, repeats), runs, seconds, seed, watch, workers,
        act="handled a message", judge="a calm run of the same messages", processes=processes,
    )
    if seed is None and calm.ends and not calm.changed:
        raise RuntimeError("`state()` is always the same as before the first message, so nothing was checked."
                           " It has to return what your code changes"
                           + (", and with `processes=True` no worker sees what another keeps in memory" if processes else ""))
    return report


def _refuses(answer):
    return answer is False


def _plain(value):
    """Rows of sqlite3 as tuples, since they can't be copied or shown."""
    if isinstance(value, sqlite3.Row):
        return tuple(value)
    if type(value) in (list, tuple):
        return type(value)(map(_plain, value))
    if type(value) is dict:
        return {key: _plain(each) for key, each in value.items()}
    return value


def _snapshot(explorer, state):
    answer, error = asked(explorer, lambda: then(state(), _plain))
    if error:
        raise RuntimeError(f"`state` ended with an error of its own: {error!r}") from error
    if answer is None:
        raise RuntimeError("`state` returned nothing. It has to return what your storage holds")
    try:
        return copy.deepcopy(answer)
    except Exception:  # what can't be copied may still be compared
        return answer


class _Calm:
    """The ends of runs where nothing goes wrong. Each is worked out once."""

    def __init__(self, make, repeats, processes):
        self.make, self.repeats, self.ends, self.changed, self.sure = make, repeats, {}, False, set()
        self.processes = processes
        self.timely = False  # whether the code ever asked for the time

    def end(self, order, times=None, other=False):
        """The state after these (action, message) one at a time. `times` says when each comes, and when the state is
        read, in seconds from the beginning. `other` changes what must not matter."""
        times = times or (0,) * (len(order) + 1)
        if not other and (order, times) in self.ends:
            return self.ends[order, times]
        world = new_world(self.processes)
        world.now += 12_345_678.9 if other else 0
        began = world.now
        explorer = Explorer(0, world, lambda file: False, 1)
        try:
            actions, state = parts(self.make(world), "state")
            before = None if self.changed else _snapshot(explorer, state)
            count = itertools.count(1)

            def refused(action, name):
                message = Message(name, f"{'other-' if other else ''}delivery-{next(count)}")
                answer, error = asked(explorer, lambda: then(actions[action](message), _refuses))
                return error is not None or answer

            left = []
            for each, at in zip(order, times):
                world.now = max(world.now, began + at)
                if refused(*each):
                    left.append(each)
            for wait in AGAIN if self.repeats else ():
                world.now += wait if left else 0
                before_it = None
                while left and left != before_it:  # one may have waited for another
                    before_it, left = left, [each for each in left if refused(*each)]
            world.now = max(world.now, began + times[-1])
            end = _snapshot(explorer, state)
        except Hung as error:
            raise RuntimeError("your code never came to an end when messages came one at a time") from error
        finally:
            try:
                explorer.finish("stop")
            finally:
                world._close()
        self.changed = self.changed or bool(before != end)
        self.timely = self.timely or bool(world._seen)
        if not other:
            self.ends[order, times] = end
        return end

    def be_sure(self, order):
        """Two calm runs have to end the same, or comparing says nothing."""
        if order in self.sure:
            return
        one, two = self.end(order), self.end(order, other=True)
        if not one == two:
            raise RuntimeError(
                "two calm runs of the same messages ended differently, so there is nothing to compare with:\n"
                f"  {_near(one, two)}\n  {_near(two, one)}\n"
                "Leave times, random ids and `message.delivery` out of `state()`, return plain data from it, and let"
                " `make` begin with empty storage each time")
        self.sure.add(order)

    def orders(self, messages, optional):
        for size in range(len(messages), -1, -1):
            for order in itertools.permutations(messages, size):
                if all(each in order or each in optional for each in messages):
                    yield order

    def closest(self, end, messages, optional, seen, now, timely):
        """None if some calm run ends so, or else the end that looks most like it. `seen` holds what the clock said to
        each message, and `now` what it says in the end. `timely` says whether anybody asked it."""
        orders = list(self.orders(messages, optional))
        if len(self.sure) < 6:
            self.be_sure(orders[0])
        if any(self.end(order) == end for order in orders):
            return None
        for order in orders:
            self.be_sure(order)
        real = (
            (order, (*times, now)) for order in orders
            for times in itertools.product(*(sorted(seen[each]) for each in order)) if list(times) == sorted(times))
        apart = ((order, tuple(itertools.accumulate((0, *gaps)))) for order in orders
                 for gaps in itertools.product(GAPS, repeat=len(order)))
        others = itertools.chain(itertools.islice(real, MOST), apart) if timely or self.timely else ()
        if any(self.end(*each) == end for each in others):
            return None
        return max((self.end(order) for order in orders), key=lambda calm: _same(repr(calm), repr(end)))


def _same(one, two):
    """How many characters they begin with in common."""
    return next((i for i, (a, b) in enumerate(zip(one, two)) if a != b), min(len(one), len(two)))


def _near(state, other):
    """The state, or if that is long, what is around the first difference."""
    text = repr(state)
    if len(text) <= 160:
        return text
    begin = max(_same(text, repr(other)) - 60, 0)
    return ("..." if begin else "") + text[begin:begin + 150] + ("..." if begin + 150 < len(text) else "")


def _drive(run, calm, crashes, repeats):
    explorer, r, began = run.explorer, run.random, run.world.now
    actions, state = parts(run.code, "state")
    messages, failed, count, came = [], set(), itertools.count(1), []

    def deliver(each, words=""):
        action, name = each

        def ended(refused):
            if refused:
                explorer.note(worker, "returns False")
                failed.add(each)
                return
            run.completed += 1
            run.acts += 1
            explorer.note(worker, "comes to its end")

        message = Message(name, f"delivery-{next(count)}")
        worker = begin(run, lambda _worker: then(actions[action](message), _refuses), ended)
        on_death, on_error = worker.on_death, worker.on_error
        came.append((each, worker.who, run.world.now))
        worker.on_death = lambda: (failed.add(each), on_death())
        worker.on_error = lambda error: (failed.add(each), on_error(error))
        what = f", for {named(actions[action])}" if len(actions) > 1 else ""
        explorer.note(worker, f"gets {name}{words}{what}")

    def one_comes():
        again = repeats and messages and (len(messages) == 3 or r.random() < 0.5)
        if explorer.count >= 6 or len(messages) == 3 and not again:
            return False
        if again:
            deliver(r.choice(messages), " again")
        else:
            messages.append((r.randrange(len(actions)), f"message-{len(messages) + 1}"))
            deliver(messages[-1])
        return True

    turns(run, r.randint(3, 60), one_comes, dying=0.1 if crashes else 0, passes=(1, 60, 600, 3600))
    explorer.stops, explorer.salt = 0, None
    for wait in AGAIN if repeats else ():
        left = None
        while failed and len(failed) != left:  # one may have waited for another
            left, those = len(failed), [each for each in messages if each in failed]
            failed.clear()
            for each in those:
                run.world.now += wait
                deliver(each, " again, hours later" if wait else " again")
                explorer.finish()
                wait = 0
    if run.world.now - began > DAY:
        return
    end = _snapshot(explorer, state)
    seen = {each: set() for each in messages}
    for each, who, at in came:
        seen[each] |= {clock - began for clock in run.world._seen.get(who, {at})}
    closest = calm.closest(end, messages, () if repeats else failed, seen, run.world.now - began,
                           bool(run.world._seen))
    if closest is not None:
        run.broken = ("The end is one that no calm run gives.\n"
                      f"  It is           {_near(end, closest)}\n  One at a time:  {_near(closest, end)}")
