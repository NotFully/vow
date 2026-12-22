"""Checks somebody's own rule."""

from .checks import Message, asked, begin, explore, named, parts, then, turns


def check_rule(make, *, crashes=True, runs=2000, seconds=10, seed=None, watch=None, workers=3, processes=False):
    """Checks that a rule of yours holds, whatever is repeated, raced or cut short.

    `make(world)` sets up storage and returns `(actions, rule)`. An action is a function, or `actions` is a list of
    them. Each takes a `message`, with an `id` that comes again if the message does. `rule()` says whether all is well:
    it returns something false or raises an `AssertionError` if not. Returning nothing at all counts as fine.

    The rule is asked when nobody is at work, also after a worker died. Pass `crashes=False` if you don't ask that much.
    With `processes=True` each worker is a process of its own, and dies by a real `kill -9`.
    There is no proved core here: your rule is the judge.
    """
    __tracebackhide__ = True  # pytest shows the story, and not our code
    return explore(
        lambda: None, make, lambda run: _drive(run, crashes), runs, seconds, seed, watch, workers,
        act="came to a normal end", judge="your own rule", processes=processes,
    )


def _drive(run, crashes):
    explorer, r, seen, count = run.explorer, run.random, [], [0]
    actions, rule = parts(run.code, "rule")

    def judge(when):
        answer, error = asked(explorer, lambda: then(rule(), lambda says: None if says is None or says else repr(says)))
        if isinstance(error, AssertionError):
            why = str(error) or "an assertion failed"
        elif error:
            raise RuntimeError(f"your rule ended with an error of its own: {error!r}") from error
        elif answer is None:
            return
        else:
            why = f"it says {answer}"
        explorer.note(None, "the rule is asked")
        run.broken = f"Your rule is broken {when}: {why}"

    def acting(action, message):
        def ended(_result):
            run.completed += 1
            run.acts += 1
            explorer.note(worker, "comes to its end")

        worker = begin(run, lambda _worker: then(action(message), lambda _result: None), ended)
        return worker

    def deliver():
        if count[0] >= 8:
            return False
        if count[0] and not explorer.live:
            judge("after this")
            if run.broken:
                return True
        count[0] += 1
        again = bool(seen) and r.random() < 0.5
        if again:
            action, name = r.choice(seen)
        else:
            action, name = r.choice(actions), f"message-{len(seen) + 1}"
            seen.append((action, name))
        worker = acting(action, Message(name, f"delivery-{count[0]}"))
        what = f", for {named(action)}" if len(actions) > 1 else ""
        explorer.note(worker, f"gets {name}{' again' if again else ''}{what}")
        return True

    judge("before anything happened")
    if run.broken:
        return
    turns(run, r.randint(3, 60), deliver, dying=0.1 if crashes else 0, passes=(1, 600, 90000))
    if not run.broken:
        judge("after this")


