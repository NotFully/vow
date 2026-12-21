"""Crashes and races your code, and asks a proved core about everything that it did."""
import collections
import gc
import inspect
import linecache
import os
import time

from .client import Core
from .explore import Crash, Explorer, Hung, World, where_from
from .models import MODELS

Message = collections.namedtuple("Message", "id delivery")
MANY = 1_000_000


class WorkFailed(Exception):
    """What your work raises when the checker lets it fail, as a call to a bank or a model can."""


class Broken(AssertionError):
    """Your code did what the proved core forbids. The text tells how."""


class Report(collections.namedtuple("Report", "runs acts crashes proved errors files")):
    """What the checker did. `errors` counts the times your code ended with an error of its own, and `files` are those
    where workers were stopped."""

    def __str__(self):
        judge = "the proved core" if self.proved else "the plain model (tested against the proved core)"
        errors = f", {self.errors} errors of your code" if self.errors else ""
        return f"{self.runs} runs, {self.crashes} crashes{errors}, {self.acts} times it was done or given out: {judge} agrees with all."


def proved():
    """Whether the proved programs run on this computer. Otherwise the plain models of them do the job."""
    if os.environ.get("VOW_CHECK_PLAIN"):
        return False
    try:
        return Core("job").decide("job 1", ["next"]) == ("run", 1)
    except Exception:
        return False


def _judge(name, histories):
    if proved():
        return Core(name).decide_many(histories)
    return [list(MODELS[name](start, commands)) for start, commands in histories]


class _Run:
    """One run of somebody's code: what the core has been told, and where the two part."""

    def __init__(self, core, start, seed, make, watched, workers):
        self.core, self.start, self.seed, self.commands, self.said = core, start, seed, [], []
        self.world, self.broken, self.acts, self.crashes, self.worked = World(), None, 0, 0, False
        self.completed, self.errors, self.error = 0, 0, None
        self.explorer = Explorer(seed, self.world, watched, workers)
        self.random = self.explorer.random
        self.code = make(self.world)

    def tell(self, command):
        self.commands.append(command)
        *_, answer = MODELS[self.core](self.start, self.commands)
        self.said.append(answer)
        return answer

    def close(self):
        try:
            self.explorer.finish("stop")
        finally:
            self.world._close()


def _explore(core, start, make, drive, runs, seconds, seed, watch, workers):
    __tracebackhide__ = True  # pytest shows the story, and not our code
    gc.collect()
    gc.freeze()  # so that collecting what each dead worker leaves takes no time
    try:
        return _explore_all(core, start, make, drive, runs, seconds, seed, where_from(watch), workers)
    finally:
        gc.unfreeze()


def _explore_all(core, start, make, drive, runs, seconds, seed, watched, workers):
    __tracebackhide__ = True  # pytest shows the story, and not our code
    began = time.monotonic()
    seeds = [seed] if seed is not None else range(runs)
    done, worst, until, stuck = [], None, None, []
    for number in seeds:
        now = time.monotonic()
        if (done or stuck) and (now - began > seconds or until and now > until):
            break
        run = _Run(core, start, number, make, watched, workers)
        try:
            drive(run)
        except Hung as error:
            if run.crashes:  # the dead one may have kept a lock of this process, so this run says nothing
                stuck.append(*error.args)
                continue
            run.broken = run.broken or f"A worker never came to an end, or said nothing for 30 seconds, at {_place(*error.args)}"
        finally:
            run.close()
        done.append(run)
        if run.broken and (worst is None or len(run.explorer.events) < len(worst.explorer.events)):
            worst, until = run, until or now + 3  # look a little longer for a story that is easier to read
    # The plain model decided during the runs, to stop them in time. Now the proved core has the last word on each.
    for run, answers in zip(done, _judge(core, [(run.start, run.commands) for run in done])):
        if answers != run.said:
            raise RuntimeError(f"the plain model of {core!r} is wrong, please report this: {run.start} {run.commands}")
    if len(stuck) > len(done):
        raise RuntimeError(f"most runs came to nothing: workers wait for one that died, at {_place(stuck[0])}")
    if worst:
        raise Broken(_story(worst))
    if any(getattr(run, "gave_back", None) == 0 and "brings one back" in str(run.explorer.events) for run in done) and not any(
        getattr(run, "gave_back", 0) for run in done
    ):
        raise RuntimeError(f"`give_back` never came to a normal end, so nothing came back. It said: {_last_error(done)!r}")
    if done and not any(run.acts for run in done):
        raise RuntimeError(f"your code never called `work`, so nothing was checked. It said: {_last_error(done)!r}")
    if done and not any(run.completed for run in done):
        error = _last_error(done)
        raise RuntimeError(f"your code never came to a normal end after the work, so nothing was checked. It said: {error!r}")
    files = sorted({os.path.basename(file) for run in done for file in run.explorer.files})
    if done and not files:
        raise RuntimeError("workers never came to a line of your code. Pass `watch` with the modules that hold it")
    return Report(len(done), sum(run.acts for run in done), sum(run.crashes for run in done), proved(),
                  sum(run.errors for run in done), files)


def _last_error(runs):
    return next((run.error for run in reversed(runs) if run.error), None)


def _place(place):
    if not place:
        return "the start"
    file, line = place
    text = linecache.getline(file, line).strip()
    return f"{os.path.basename(file)}:{line}" + (f"  `{text}`" if text else "")


def _story(run):
    lines = [run.broken + ".", ""]
    events = run.explorer.events
    kept = [
        event for i, event in enumerate(events)
        if event[1] != "stands still" or next((e[1] for e in events[i + 1:] if e[0] == event[0]), None) != "stands still"
    ]
    for number, (worker, text, place) in enumerate(kept, 1):
        lines.append(f"{number:3}. {worker + ' ' if worker else ''}{text}" + (f"\n       at {_place(place)}" if place else ""))
    lines += ["", f"The core was told: {', '.join(run.commands)}", f"To see it again, pass seed={run.seed}"]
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
    return _explore(
        "job", f"job {MANY if limit is None else limit}", make,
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
                    explorer.note(worker, f"is at it for {_span(took)}")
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
                return _NOTHING

            async def async_work(*_arguments, **_named):
                work()

            result = run.code(message, async_work if inspect.iscoroutinefunction(run.code) else work)
            return _then(result, lambda: done(mine, True))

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
            _dies(run, worker)

        worker.on_death, worker.on_error = on_death, on_error
        return worker

    # To go past a limit, a run needs many tries that fail, so some runs fail nearly always.
    failing = r.choice([0.1, 0.5, 0.9]) if limit else 0.1
    messages, most = 0, max(6, 3 * (limit or 0) + 4)
    for _ in range(r.randint(2, 40 + 16 * (limit or 0))):
        if run.broken:
            break
        ready = explorer.waiting()
        if not explorer.live and r.random() < 0.4:
            passed = r.choice([1, 30, 600, 7200, 90000])
            run.world.now += passed
            explorer.note(None, f"{_span(passed)} pass")
        if len(explorer.live) < explorer.limit and (not ready or r.random() < 0.3) and messages < most:
            messages += 1
            again = bool(ids) and r.random() < 0.7
            ids.append(r.choice(ids) if again else f"message-{len(set(ids)) + 1}")
            worker = deliver(Message(ids[-1], f"delivery-{messages}"))
            explorer.note(worker, f"gets {ids[-1]}{' as well' if again and explorer.live[:-1] else ' again' if again else ''}")
        elif ready:
            worker = r.choice(ready)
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


_NOTHING = _Nothing()


def _dies(run, worker):
    run.crashes += 1
    run.explorer.note(worker, "dies")


def _mortal(run, worker):
    worker.on_death = lambda: _dies(run, worker)


def _span(seconds):
    for size, name in ((86400, "days"), (3600, "hours"), (60, "minutes")):
        if seconds >= size:
            return f"{seconds / size:.3g} {name}"
    return f"{seconds:.3g} seconds"


def _settled(run):
    """Whether the job needs nobody any more. If the work went well once, your code may know that, whatever happened next."""
    return run.worked or bool(run.commands) and list(MODELS["job"](run.start, [*run.commands, "next"]))[-1][0] in ("finished", "give_up")


def _why(answer):
    if answer[0] == "busy":
        return "The work was done twice at once"
    if answer[0] == "finished":
        return "The work was done again after the job was done"
    return "The work was done more often than the limit allows"


def _then(result, action):
    """Does something after the user's function has returned, async or not."""
    if inspect.iscoroutine(result):

        async def wait():
            await result
            action()

        return wait()
    action()
    return None


def check_limit(make, limit, *, runs=2000, seconds=10, seed=None, watch=None, workers=3):
    """Checks that no more than `limit` are given out: coupons, seats without numbers, licences, places in a class.

    `make(world, limit)` sets up storage with `limit` of them and returns `take()`, which says yes with something true.
    Or it returns `(take, give_back)`. Then what was taken comes back now and then, and may be given out once more.
    """
    __tracebackhide__ = True  # pytest shows the story, and not our code
    if not 0 <= limit <= 30:
        raise ValueError("this search reaches limits from 0 to 30. Test with a small one")
    return _explore(
        "stock", f"stock {limit}", lambda world: make(world, limit), lambda run: _drive_limit(run, limit),
        runs, seconds, seed, watch, workers,
    )


def _drive_limit(run, limit):
    explorer, r = run.explorer, run.random
    take, give_back = run.code if isinstance(run.code, tuple) else (run.code, None)
    held, returned = [0], [0]

    def returns():
        """Give-backs that are under way and haven't counted yet."""
        return sum(1 for worker in explorer.live if worker.action is returning and worker.state == "ready")

    def taking(worker):
        result = take()
        if inspect.iscoroutine(result):

            async def wait():
                given(worker, await result)

            return wait()
        given(worker, result)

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
            run.tell("return 1")
            explorer.note(worker, "brings one back")
        result = give_back()
        returned[0] += 1
        return result

    started = 0
    for _ in range(r.randint(5, 60 + 6 * limit)):
        if run.broken:
            return
        ready = explorer.waiting()
        if len(explorer.live) < explorer.limit and (not ready or r.random() < 0.3) and started < 2 * limit + 6:
            started += 1
            back = give_back and held[0] - returns() > 0 and r.random() < 0.4
            worker = explorer.start(returning if back else taking)
            _mortal(run, worker)
            worker.on_error = lambda error: (setattr(run, "errors", run.errors + 1), setattr(run, "error", error))
        elif ready:
            worker = r.choice(ready)
            explorer.resume(worker, "die" if worker.state == "paused" and r.random() < 0.05 else "go")
        elif explorer.live:
            explorer.wait()
        else:
            break
    explorer.finish()
    run.gave_back = returned[0]


__all__ = ["Broken", "Message", "Report", "WorkFailed", "check_job", "check_limit", "proved"]
