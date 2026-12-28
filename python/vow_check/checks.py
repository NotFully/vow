"""Crashes and races your code, and asks a proved core about everything that it did."""
import collections
import gc
import inspect
import itertools
import linecache
import os
import random
import re
import sys
import time
import warnings

from .book import Book, proved, settle
from .explore import Crash, Explorer, Hung, SharedWorld, World, where_from
from .models import MODELS
from .wire import CUTS

Message = collections.namedtuple("Message", "id delivery")
MANY = 1_000_000


class WorkFailed(Exception):
    """What your work raises when the checker lets it fail, as a call to a bank or a model can."""


class Silence(TimeoutError):
    """The bank said nothing in time. Whether the money went is anybody's guess."""


class Broken(AssertionError):
    """Your code did what the proved core forbids. The text tells how."""


class TooFewRuns(UserWarning):
    """The check ended before it had stopped a worker once at every place, so "nothing found" says little."""


class Report(collections.namedtuple("Report", "runs acts crashes proved errors files judge cuts missed complete",
                                    defaults=[None, 0, (), True])):
    """What the checker did. `errors` counts the times your code ended with an error of its own, and `files` are those
    where workers were stopped. `judge` is set if that was your own rule. `cuts` counts the connections that were cut.
    `missed` are the lines, such as "shop.py:12", of the functions that workers came to, where nobody was ever stopped.
    `complete` says whether a worker was stopped once at every place that it came to, one after the other."""

    def __str__(self):
        judge = self.judge or ("the proved core" if self.proved else "the plain model (tested against the proved core)")
        errors = f", {self.errors} errors of your code" if self.errors else ""
        cuts = f", {self.cuts} cut connections" if self.cuts else ""
        return f"{self.runs} runs, {self.crashes} crashes{cuts}{errors}, {self.acts} times it was done or given out: {judge} agrees with all."


class Plan(collections.namedtuple("Plan", "story what stop then", defaults=[0])):
    """A run where one worker is stopped at its stop number `stop`, and then somebody else goes. `what` says what
    happens to it: it only `waits`, or time `passes` as well, or it `dies`. Or its request number `stop` through a proxy
    loses the connection, `unsent` or `unanswered`. The other one goes to its end, or to its stop
    number `then` and waits there for the first. `story` is the seed of everything else."""

    def __str__(self):
        return f"{self.story}-{self.what}-{self.stop}" + (f"-{self.then}" if self.then else "")

    @classmethod
    def read(cls, text):
        found = re.fullmatch(rf"(\d+)-({'|'.join(WAYS + CUTS)})-(\d+)(?:-(\d+))?", text)
        if not found:
            raise ValueError(f"there is no seed {text!r}. It is a number, or text such as '3-dies-7'")
        story, what, stop, other = found.groups()
        return cls(int(story), what, int(stop), int(other or 0))


class Short(collections.namedtuple("Short", "story without")):
    """The run of the seed `story`, which is up to chance, `without` some of its turns."""

    def __str__(self):
        spans = []
        for turn in self.without:
            if spans and spans[-1][1] == turn - 1:
                spans[-1][1] = turn
            else:
                spans.append([turn, turn])
        return f"{self.story}-without-" + ".".join(f"{a}" if a == b else f"{a}-{b}" for a, b in spans)

    @classmethod
    def read(cls, text):
        """None if it isn't such a seed."""
        found = re.fullmatch(r"(\d+)-without-(\d+(?:-\d+)?(?:\.\d+(?:-\d+)?)*)", text)
        if not found:
            return None
        spans = [[int(turn) for turn in span.split("-")] for span in found[2].split(".")]
        return cls(int(found[1]), tuple(turn for span in spans for turn in range(span[0], span[-1] + 1)))


WAYS = ("waits", "dies", "passes")
SHORTEN = 3  # seconds for leaving out what a story doesn't need
TRIES = 5  # of a given seed, since a matter of milliseconds may not show the first time
STOPS = 1000  # of one worker, that are tried one after the other
ROUND = 100  # so many of them in one way, before it is the turn of the next way


def plans(tried, complete):
    """In each story, every place to stop the first worker, one after the other. Then some places to stop both.
    `tried` holds the last run, which says whether there was such a place, and whether there is a wire to cut.
    `complete` gets a yes or no when the first story is over."""
    yield Plan(0, WAYS[0], 1)
    for story in itertools.count():
        most = 0
        ways = list(CUTS + WAYS if tried[-1].world._cutter.proxies else WAYS)
        for begin in range(1, STOPS + 1, ROUND):
            for what in ways[:]:
                for stop in range(begin, begin + ROUND):
                    yield Plan(story, what, stop)
                    if not tried[-1].reached:
                        ways.remove(what)
                        break
                    most = max(most, stop if what in WAYS else 0)
        complete.append(not ways)  # or there are more places than that
        r = random.Random(story)
        for _ in range(min(most * most, 20)):
            yield Plan(story, r.choice(WAYS), r.randint(1, most), r.randint(1, most))


class _Run:
    """One run of somebody's code: what the core has been told, and where the two part."""

    def __init__(self, book, seed, make, watched, workers, processes):
        self.seed, self.book, self.books = seed, book, [book] if book else []
        self.world, self.broken, self.acts, self.crashes, self.worked = new_world(processes), None, 0, 0, False
        self.completed, self.errors, self.error, self.returns, self.returned = 0, 0, None, 0, 0
        self.plan, self.reached = seed if isinstance(seed, Plan) else None, False
        self.story = seed if isinstance(seed, int) else seed.story
        self.without, self.played = frozenset(seed.without if isinstance(seed, Short) else ()), []
        self.whose = {}  # turn: the worker who came or went on
        self.explorer = Explorer(self.story, self.world, watched, workers)
        self.random = self.explorer.random
        self.cutter = self.world._cutter
        self.cutter.seed, self.cutter.tell = seed if self.plan else self.story, self.explorer.cut
        try:
            self.code = make(self.world)
        except BaseException:
            self.world._close()
            raise
        if inspect.iscoroutine(self.code):
            self.code.close()
            self.world._close()
            raise TypeError("`make` can't be async itself, only what it returns")

    def tell(self, command):
        return self.book.tell(command)

    def turns(self, number):
        """The turns of a run that is up to chance. Each has luck of its own, so one can be left out and the others
        stay much as they were."""
        for turn in range(number):
            if turn not in self.without:
                self.random.seed(f"{self.story} {turn}")
                self.played.append(turn)
                self.explorer.turn, self.explorer.moved = turn, None
                yield turn
                self.whose[turn] = self.explorer.moved
        self.random.seed(f"{self.story} end")

    def pick(self, ready):
        """One of them by chance, and mostly the same one if somebody else had never come."""
        return max(ready, key=lambda worker: random.Random(f"{self.story} {self.explorer.turn} {worker.born}").random())

    def close(self):
        try:
            self.explorer.finish("stop")
        finally:
            self.world._close()


def new_world(processes):
    return SharedWorld() if processes else World()


def explore(new_book, make, drive, runs, seconds, seed, watch, workers, act="called `work`", judge=None, processes=False):
    __tracebackhide__ = True  # pytest shows the story, and not our code
    if runs < 1 or workers < 1:
        raise ValueError("`runs` and `workers` are whole numbers from 1")
    if processes and not hasattr(os, "fork"):
        raise RuntimeError("`processes=True` needs `fork`, which Windows doesn't have")
    gc.collect()
    gc.freeze()  # so that collecting what each dead worker leaves takes no time
    try:
        return _explore_all(new_book, make, drive, runs, seconds, seed, where_from(watch), workers, act, judge, processes)
    finally:
        gc.unfreeze()


def _explore_all(new_book, make, drive, runs, seconds, seed, watched, workers, act, judge, processes):
    __tracebackhide__ = True  # pytest shows the story, and not our code
    began = time.monotonic()
    done, worst, lucky, first, until, stuck, tried, complete = [], None, None, None, None, [], [], []

    def same_again(number):
        """Whether the seed shows a bug a second time. It may not, if it was a matter of milliseconds."""
        run = _Run(new_book(), number, make, watched, workers, processes)
        try:
            drive(run)
        except Hung:
            return False
        finally:
            run.close()
        return bool(run.broken)

    def shorter(run):
        """The same bug with fewer turns: leaves out all those of one worker, or half of them, a quarter, and so on."""
        end, tried_before = time.monotonic() + SHORTEN, set()

        def ways():
            for worker in dict.fromkeys(run.whose.values()):
                yield [turn for turn in run.played if run.whose.get(turn) is worker]
            size = len(run.played)
            while size > 1:
                size = (size + 1) // 2
                for at in range(0, len(run.played), size):
                    yield run.played[at:at + size]

        def better():
            for turns in ways():
                without = tuple(sorted(run.without.union(turns)))
                if without in tried_before:
                    continue
                if time.monotonic() > end:
                    return None
                tried_before.add(without)
                other = _Run(new_book(), Short(run.story, without), make, watched, workers, processes)
                try:
                    drive(other)
                except Hung:
                    return None  # waiting for that again and again takes too long
                finally:
                    other.close()
                if other.broken and len(other.explorer.events) <= len(run.explorer.events) and same_again(other.seed):
                    other.steady = True
                    done.append(other)
                    return other
            return None

        while found := better():
            run = found
        return run

    if isinstance(seed, str):
        seed = Short.read(seed) or Plan.read(seed)
    # Half of the runs go through the places one after the other, and half are up to chance.
    each = itertools.chain.from_iterable(zip(itertools.count(), plans(tried, complete)))
    for number in [seed] * TRIES if seed is not None else itertools.islice(each, runs):
        now = time.monotonic()
        if (done or stuck) and (now - began > seconds or until and now > until):
            break
        run = _Run(new_book(), number, make, watched, workers, processes)
        if run.plan:
            tried[:] = [run]
        hung = False
        try:
            drive(run)
        except Hung as error:
            hung = True
            if run.crashes and not processes:  # the dead one may have kept a lock of this process, so this run says nothing
                stuck.append(*error.args)
                continue
            run.broken = run.broken or f"A worker never came to an end, or said nothing for 30 seconds, at {_place(*error.args)}"
        finally:
            run.close()
        done.append(run)
        if run.broken:
            # Look a little longer for a story that is easier to read, and longer still for one that comes again.
            run.steady = seed is not None or hung or same_again(number)
            if not run.plan and not hung and run.steady and (
                    lucky is None or len(run.explorer.events) < len(lucky.explorer.events)):
                lucky = run
            if worst is None or (not run.steady, len(run.explorer.events)) < (not worst.steady, len(worst.explorer.events)):
                worst = run
            if seed is not None:
                break
            first = first or now
            until = first + (3 if worst.steady else 10)
    if lucky and seed is None:
        worst = min(worst, shorter(lucky), key=lambda run: (not run.steady, len(run.explorer.events)))
    # The plain model decided during the runs, to stop them in time. Now the proved core has the last word on each.
    by_proof = settle(book for run in done for book in run.books)
    if len(stuck) > len(done):
        raise RuntimeError(f"most runs came to nothing: workers wait for one that died, or never end, at {_place(stuck[0])}")
    if worst:
        raise Broken(_story(worst))
    if any(run.returns for run in done) and not any(run.returned for run in done):
        raise RuntimeError(f"what gives back never came to a normal end, so nothing came back. It said: {_last_error(done)!r}")
    if done and not any(run.acts for run in done):
        raise RuntimeError(f"your code never {act}, so nothing was checked. It said: {_last_error(done)!r}")
    error = _last_error(done)
    if done and not any(run.completed for run in done) and (seed is None or error):  # one run alone may have no such end
        raise RuntimeError(f"your code never came to a normal end after the work, so nothing was checked. It said: {error!r}")
    if done and any(run.cutter.proxies for run in done) and not any(run.cutter.requests for run in done):
        raise RuntimeError("nothing went through the proxy, so no connection was cut. Your code has to connect to the"
                           " address that `world.proxy` returns")
    files = sorted({os.path.basename(file) for run in done for file in run.explorer.files})
    if done and not files:
        raise RuntimeError("workers never came to a line of your code. Pass `watch` with the modules that hold it")
    missed = _missed(done)
    whole = seed is not None or complete[:1] == [True]
    if not whole:
        _warn(len(done), time.monotonic() - began, missed, bool(complete))
    return Report(len(done), sum(run.acts for run in done), sum(run.crashes for run in done), by_proof,
                  sum(run.errors for run in done), files, judge, sum(run.cutter.cuts for run in done),
                  [f"{os.path.basename(file)}:{line}" for file, line in missed], whole)


def _missed(runs):
    return sorted(set().union(*(run.explorer.places for run in runs)) - set().union(*(run.explorer.stopped for run in runs)))


def _warn(runs, seconds, missed, too_long):
    why = (f"your code has more than {STOPS} places to stop a worker, and only the first {STOPS} were tried one after the other"
           if too_long else f"{runs} runs in {seconds:.2g} seconds were too few to stop a worker once at every place of your code")
    where = "".join(f"\n  {_place(place)}" for place in missed[:5])
    more = f"\n  and {len(missed) - 5} more, see `report.missed`" if len(missed) > 5 else ""
    advice = "Check smaller parts of it" if too_long else "Give it more `seconds` or `runs`"
    level, frame, mine = 1, sys._getframe(), os.path.dirname(__file__)
    while frame and os.path.dirname(frame.f_code.co_filename) == mine:  # the line of the test, and not ours
        level, frame = level + 1, frame.f_back
    warnings.warn(f"nothing was found, but {why}. {advice}." + (f" Nobody was stopped at:{where}{more}" if where else ""),
                  TooFewRuns, stacklevel=level)


def _last_error(runs):
    return next((run.error for run in reversed(runs) if run.error), None)


def _place(place):
    if not place:
        return "the start"
    file, line = place
    text = linecache.getline(file, line).strip()
    return f"{os.path.basename(file)}:{line}" + (f"  `{text}`" if text else "")


def _story(run):
    lines = [run.broken + ("" if "\n" in run.broken else "."), ""]
    events = run.explorer.events
    kept = [
        event for i, event in enumerate(events)
        if event[1] != "stands still" or next((e[1] for e in events[i + 1:] if e[0] == event[0]), None) != "stands still"
    ]
    for number, (worker, text, place) in enumerate(kept, 1):
        lines.append(f"{number:3}. {worker + ' ' if worker else ''}{text}" + (f"\n       at {_place(place)}" if place else ""))
    told = [f"The core was told: {', '.join(run.book.commands)}"] if run.book else []
    seed = run.seed if isinstance(run.seed, int) else repr(str(run.seed))
    luck = "" if run.steady else "It was a matter of milliseconds, so it may take a few tries. "
    lines += ["", *told, f"{luck}To see it again, pass seed={seed}"]
    return "\n".join(lines)


def check_job(make, *, limit=None, runs=2000, seconds=10, seed=None, watch=None, workers=3, work_takes=0, must_finish=False):
    """Checks that a job runs once at a time, never again after it is done, and no more than `limit` times.

    `make(world)` sets up empty storage and returns `deliver(message, work)`, your code that handles one message of
    the queue. It calls `work()` for the thing that must not happen twice. Both may be `async`.

    Every message is about the same job. `message.id` stays the same when the queue gives a message to a second worker,
    and `message.delivery` is new each time, like the receipt of SQS. That worker may come while the first one lives.

    Your code may be stopped at any line of it, and another worker may go first, or this one may die. "Your code" is
    what is under the current folder, or the modules in `watch`.

    Let leases use `world.clock`, or they never end here. The clock moves on when nobody is at work. With `work_takes`
    the work itself takes up to so many seconds of it, and that shows leases which are too short.

    `must_finish` also checks that the job doesn't get stuck once the crashes are over.
    """
    __tracebackhide__ = True  # pytest shows the story, and not our code
    if limit is not None and must_finish:
        raise ValueError("`must_finish` and `limit` together: code that counts a try before the work may use up its tries"
                         " without the checker seeing them, and then it rightly stops")
    if limit is not None and not 1 <= limit <= 10:
        raise ValueError("this search reaches limits from 1 to 10. A test needs no bigger one")
    return explore(
        lambda: Book("job", f"job {MANY if limit is None else limit}"), make,
        lambda run: _drive_job(run, work_takes, must_finish, limit), runs, seconds, seed, watch, workers,
    )


def _drive_job(run, work_takes, must_finish, limit):
    explorer, r, ids, tries = run.explorer, run.random, [], {}

    def attempt(message, tame=False):
        def action(mine):
            def before(worker):
                explorer.at_work.add(worker)
                with explorer.lock:
                    answer = run.tell("next")
                    if answer[0] == "run":
                        tries[worker], run.acts = answer[1], run.acts + 1
                        explorer.note(worker, f"does the work, try {answer[1]}")
                    else:
                        explorer.note(worker, "does the work AGAIN")
                        run.broken = run.broken or _why(answer)
                worker.pause()

            def after(worker):
                if work_takes and not tame:
                    took = worker.random.uniform(0, work_takes)
                    run.world.now += took
                    explorer.note(worker, f"is at it for {span(took)}")
                worker.pause()
                if not tame and worker.random.random() < failing:
                    explorer.note(worker, "sees its work fail")
                    failed(worker)
                    raise WorkFailed("the checker let this fail")
                run.worked = True

            def work(*_arguments, **_named):
                worker = explorer.calling(mine)
                if worker.dead:
                    raise Crash  # a dead process does nothing more, even if its code caught its death
                try:
                    before(worker)
                    after(worker)
                finally:
                    explorer.at_work.discard(worker)
                return NOTHING

            async def async_work(*_arguments, **_named):
                work()

            result = run.code(message, async_work if inspect.iscoroutinefunction(run.code) else work)
            return then(result, lambda _: done(mine, True))

        return action

    def failed(worker):
        with explorer.lock:
            if worker in tries:
                run.tell(f"failed {tries.pop(worker)}")

    def done(worker, normally=False):
        with explorer.lock:
            run.completed += normally and worker in tries  # a normal end after its own work
            if worker in tries:
                run.tell(f"done {tries.pop(worker)}")
                explorer.note(worker, "has done the job")

    def deliver(message, tame=False):
        worker = explorer.start(attempt(message, tame))

        def on_error(error):
            failed(worker)
            if not isinstance(error, WorkFailed):  # a failure that the checker made isn't your code's
                run.errors, run.error = run.errors + 1, error
                explorer.note(worker, f"ends with {type(error).__name__}: {str(error)[:80]}")

        def on_death():
            failed(worker)
            dies(run, worker)

        worker.on_death, worker.on_error = on_death, on_error
        return worker

    # To go past a limit, a run needs many tries that fail, so some runs fail nearly always.
    failing = r.choice([0.1, 0.5, 0.9]) if limit else 0.1
    messages, most = 0, max(6, 3 * (limit or 0) + 4)

    def one_comes():
        nonlocal messages
        messages += 1
        again = bool(ids) and r.random() < 0.7
        ids.append(r.choice(ids) if again else f"message-{len(set(ids)) + 1}")
        worker = deliver(Message(ids[-1], f"delivery-{messages}"))
        explorer.note(worker, f"gets {ids[-1]}{' as well' if again and explorer.live[:-1] else ' again' if again else ''}")
        return worker

    if run.plan:
        follow(run, one_comes, passes=(1, 30, 600, 7200, 90000), idle=True)
    else:
        run.cutter.by_chance()
    for _ in run.turns(0 if run.plan else r.randint(2, 40 + 16 * (limit or 0))):
        if run.broken:
            break
        ready = explorer.waiting()
        if not explorer.live and r.random() < 0.4:
            passed = r.choice([1, 30, 600, 7200, 90000])
            run.world.now += passed
            explorer.note(None, f"{span(passed)} pass")
        if len(explorer.live) < explorer.limit and (not ready or r.random() < 0.3) and messages < most:
            one_comes()
        elif ready:
            worker = run.pick(ready)
            explorer.resume(worker, "die" if worker.state == "paused" and r.random() < 0.15 else "go")
        elif explorer.live:
            explorer.wait()
        else:
            break
    if not run.broken:
        explorer.finish(until=lambda: run.broken)
    if must_finish and not run.broken and not _settled(run):
        for number in range(3):
            run.world.now += 90000
            worker = deliver(Message(f"late-{number}", f"late-delivery-{number}"), tame=True)
            explorer.note(worker, f"gets late-{number}, a day later")
            explorer.finish()
            if run.broken or _settled(run):
                return
        run.broken = "The job got stuck: the work never went well, and nobody does it any more"


class _Nothing:
    """What `work` returns: nothing, which `await` also takes, for an async handler that awaits a work that isn't."""

    def __await__(self):
        return iter(())

    def __bool__(self):
        return False

    def __repr__(self):
        return "None"


NOTHING = _Nothing()


def dies(run, worker):
    run.crashes += 1
    run.explorer.note(worker, "is killed" if run.explorer.processes else "dies")


def _mortal(run, worker):
    worker.on_death = lambda: dies(run, worker)


def turns(run, number, begin, dying=0.1, passes=()):
    """Lets the explorer play: somebody begins, goes on, or dies, or one of `passes` seconds pass."""
    if run.plan:
        return follow(run, begin, dying, passes)
    explorer, r = run.explorer, run.random

    def pass_some():
        passed = r.choice(passes)
        run.world.now += passed
        explorer.note(None, f"{span(passed)} pass")

    run.cutter.by_chance()
    resting, explorer.salt = {}, r.choice([None, r.random()])
    for turn in run.turns(number):
        if run.broken:
            return
        ready = explorer.waiting()
        ready = [worker for worker in ready if resting.get(worker, 0) <= turn] or (
            ready if len(explorer.live) >= explorer.limit else [])
        if passes and not explorer.at_work and r.random() < 0.1:
            pass_some()
        elif len(explorer.live) < explorer.limit and (not ready or r.random() < 0.3) and begin():
            continue
        elif ready:
            worker = run.pick(ready)
            explorer.resume(worker, "die" if worker.state == "paused" and r.random() < dying else "go")
            if worker.state == "paused" and worker.place and explorer.is_hot(worker.place[1]) and r.random() < 0.7:
                resting[worker] = turn + r.randint(5, 25)
                if passes and not explorer.at_work and r.random() < 0.5:
                    pass_some()
        elif explorer.waiting():
            resting.clear()  # nobody else has anything to do
        elif explorer.live:
            explorer.wait()
        else:
            return
    if not run.broken:
        explorer.finish(until=lambda: run.broken)


def follow(run, begin, dying=0.1, passes=(), idle=False):
    """Goes by the plan of this run. `begin` starts somebody and says yes, if there is still something to do. With
    `idle` no time passes while somebody lives."""
    explorer, r, plan = run.explorer, run.random, run.plan

    def comes():
        """The one who came, or None."""
        before = explorer.count
        return explorer.live[-1] if begin() and explorer.count > before and explorer.live and not run.broken else None

    def goes(worker, stops=None):
        """Lets it go on to that stop. Says whether it came there, and not to its end, or to a lock of somebody else."""
        while worker and not run.broken:
            explorer.resume(worker)
            quiet = time.monotonic() + (0.05 if explorer.live[1:] else explorer._hung())
            while worker.state == "running" and time.monotonic() < quiet:
                explorer.wait()
            if worker.state != "paused":
                return False
            if stops is not None:
                stops -= 1
                if not stops:
                    return True
        return False

    if plan.what == "dies" and not dying or plan.what == "passes" and (idle or not passes):
        return  # nobody dies here, or no time passes, so this is no other run than one that waits
    explorer.stops = 0
    for _ in range(r.choice([0, 1, 1, 2])):  # what happened before
        goes(comes())
    first = comes()
    if plan.what in CUTS:
        run.cutter.at(plan.stop, plan.what)
        goes(first)
        run.reached, run.cutter.active = run.cutter.count >= plan.stop, False
    else:
        explorer.stops = 1
        run.reached = goes(first, plan.stop)
    if not run.reached:
        explorer.stops = 0
    elif plan.what == "dies":
        explorer.resume(first, "die")
    if plan.what in ("dies", "passes") and passes and not explorer.at_work and not (idle and explorer.live):
        passed = r.choice(passes)
        run.world.now += passed
        explorer.note(None, f"{span(passed)} pass")
    explorer.stops = 1 if plan.then else 0
    if goes(comes(), plan.then or None):
        explorer.stops = 0
        if first in explorer.waiting():
            goes(first)
    explorer.stops = 0
    if not run.broken:
        explorer.finish(until=lambda: run.broken)
    if r.random() < 0.7:  # what comes after may show what went wrong
        goes(comes())
        if not run.broken:
            explorer.finish(until=lambda: run.broken)


def asked(explorer, function):
    """What the user's function answers, and the error it ended with. It has a thread of its own, since it may wait for
    a lock that a dead worker kept."""
    answers, errors, cutting = [None], [None], explorer.world._cutter.active
    worker = explorer.start(lambda _worker: function(), answers.append, traced=False)
    explorer.count -= 1  # it isn't one of the workers of the story
    worker.on_error = errors.append
    explorer.finish()
    explorer.world._cutter.active = cutting
    return answers[-1], errors[-1]


def parts(code, name):
    """The actions, and the function that comes with them."""
    if not isinstance(code, tuple) or len(code) != 2 or not callable(code[1]):
        raise TypeError(f"`make` has to return (actions, {name})")
    actions = [code[0]] if callable(code[0]) else list(code[0])
    if not actions or not all(map(callable, actions)):
        raise TypeError("`actions` is a function, or a list of them")
    return actions, code[1]


def named(action):
    return getattr(action, "__name__", "an action").replace("<lambda>", "a lambda")


def begin(run, action, finished=None):
    """A new worker, whose death and errors are noted."""
    worker = run.explorer.start(action, finished)

    def on_error(error):
        if not isinstance(error, (WorkFailed, Silence)):  # what the checker made fail isn't your code's
            run.errors, run.error = run.errors + 1, error
            run.explorer.note(worker, f"ends with {type(error).__name__}: {str(error)[:80]}")

    worker.on_death, worker.on_error = lambda: dies(run, worker), on_error
    return worker


def happens(run, worker, keys, key, what, tries, effect):
    """The world's side of what your code does out there, for `what`. It may fail, or it is done and nothing is heard.
    `keys` are the idempotency keys that it knows, and `effect` is called with the lock if something really happens."""
    explorer, luck = run.explorer, worker.random.random()
    with explorer.lock:
        if luck < 0.1 and (key is None or key not in keys):
            explorer.note(worker, f"{tries}, and it fails")
            raise WorkFailed("the checker let this fail, and nothing was done")
        if key is not None and key in keys:
            if keys[key] != what:
                raise ValueError(f"the key {key!r} was used for {keys[key]}, and now for {what}")
            explorer.note(worker, f"does it again with the key {key!r}, and nothing more happens")
        else:
            if key is not None:
                keys[key] = what
            run.acts += 1
            effect()
        if luck > 0.9:
            explorer.note(worker, "hears nothing back")
            raise Silence("no answer came in time")


def span(seconds):
    for size, name in ((86400, "days"), (3600, "hours"), (60, "minutes")):
        if seconds >= size:
            return f"{seconds / size:.3g} {name}"
    return f"{seconds:.3g} seconds"


def _settled(run):
    """Whether the job needs nobody any more. If the work went well once, your code may know that, whatever happened next."""
    return run.worked or bool(run.book.commands) and list(MODELS["job"](run.book.start, [*run.book.commands, "next"]))[-1][0] in ("finished", "give_up")


def _why(answer):
    if answer[0] == "busy":
        return "The work was done twice at once"
    if answer[0] == "finished":
        return "The work was done again after the job was done"
    return "The work was done more often than the limit allows"


def then(result, action):
    """Does something after the user's function has returned, async or not."""
    if inspect.iscoroutine(result):

        async def wait():
            return action(await result)

        return wait()
    return action(result)


def check_limit(make, limit, *, runs=2000, seconds=10, seed=None, watch=None, workers=3):
    """Checks that no more than `limit` are given out: coupons, seats without numbers, licences, places in a class.

    `make(world, limit)` sets up storage with `limit` of them and returns `take()`, which says yes with something true.
    Or it returns `(take, give_back)`. Then what was taken comes back now and then, and may be given out once more.
    """
    __tracebackhide__ = True  # pytest shows the story, and not our code
    if not 0 <= limit <= 30:
        raise ValueError("this search reaches limits from 0 to 30. Test with a small one")
    return explore(
        lambda: Book("stock", f"stock {limit}"), lambda world: make(world, limit), lambda run: _drive_limit(run, limit),
        runs, seconds, seed, watch, workers, act="gave one out",
    )


def _drive_limit(run, limit):
    explorer, r = run.explorer, run.random
    take, give_back = run.code if isinstance(run.code, tuple) else (run.code, None)
    held = [0]

    def returns():
        """Give-backs that are under way and haven't counted yet."""
        return sum(1 for worker in explorer.live if worker.action is returning and worker.state == "ready")

    def taking(worker):
        return then(take(), lambda result: given(worker, result))

    def given(worker, result):
        run.completed += 1
        if not result:
            explorer.note(worker, "is told no")
            return
        with explorer.lock:
            answer, held[0], run.acts = run.tell("take 1"), held[0] + 1, run.acts + 1
            explorer.note(worker, f"is given one, so {held[0]} of {limit} are out")
            if answer[0] != "given":
                run.broken = run.broken or f"{held[0]} were given out, and there are only {limit}"

    def returning(worker):
        # From here on it may be given out again, even if this worker dies on the way.
        with explorer.lock:
            held[0] -= 1
            run.returns += 1
            run.tell("return 1")
            explorer.note(worker, "brings one back")
        return then(give_back(), came_back)

    def came_back(_result):
        run.returned += 1

    started = 0

    def one_comes():
        nonlocal started
        started += 1
        back = give_back and held[0] - returns() > 0 and r.random() < 0.4
        worker = explorer.start(returning if back else taking)
        _mortal(run, worker)
        worker.on_error = lambda error: (setattr(run, "errors", run.errors + 1), setattr(run, "error", error))
        return worker

    if run.plan:
        for _ in range(max(limit - 1, 0) if r.random() < 0.7 else 0):  # so that little is left
            one_comes()
            explorer.stops = 0
            explorer.finish()
        return follow(run, one_comes)
    run.cutter.by_chance()
    for _ in run.turns(r.randint(5, 60 + 6 * limit)):
        if run.broken:
            return
        ready = explorer.waiting()
        if len(explorer.live) < explorer.limit and (not ready or r.random() < 0.3) and started < 2 * limit + 6:
            one_comes()
        elif ready:
            worker = run.pick(ready)
            explorer.resume(worker, "die" if worker.state == "paused" and r.random() < 0.05 else "go")
        elif explorer.live:
            explorer.wait()
        else:
            break
    explorer.finish()

