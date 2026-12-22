"""Checks somebody's own rule."""

from .checks import Message, begin, explore, then, turns


def check_rule(make, *, crashes=True, runs=2000, seconds=10, seed=None, watch=None, workers=3):
    """Checks that a rule of yours holds, whatever is repeated, raced or cut short.

    `make(world)` sets up storage and returns `(actions, rule)`. An action is a function, or `actions` is a list of
    them. Each takes a `message`, with an `id` that comes again if the message does. `rule()` says whether all is well:
    it returns something false or raises an `AssertionError` if not. Returning nothing at all counts as fine.

    The rule is asked when nobody is at work, also after a worker died. Pass `crashes=False` if you don't ask that much.
    There is no proved core here: your rule is the judge.
    """
    __tracebackhide__ = True  # pytest shows the story, and not our code
    return explore(
        lambda: None, make, lambda run: _drive(run, crashes), runs, seconds, seed, watch, workers,
        act="came to a normal end", judge="your own rule",
    )


def _drive(run, crashes):
    explorer, r, seen, count = run.explorer, run.random, [], [0]
    if not isinstance(run.code, tuple) or len(run.code) != 2 or not callable(run.code[1]):
        raise TypeError("`make` has to return (actions, rule)")
    actions, rule = run.code
    actions = [actions] if callable(actions) else list(actions)
    if not actions or not all(map(callable, actions)):
        raise TypeError("`actions` is a function, or a list of them")

    def judge(when):
        """Asks the rule in a thread of its own, since it may wait for a lock that a dead worker kept."""

        def said(worker):
            def verdict(answer):
                if answer is not None and not answer:
                    broken(f"it says {answer!r}")

            return then(rule(), verdict)

        def broken(why):
            explorer.note(None, "the rule is asked")
            run.broken = f"Your rule is broken {when}: {why}"

        def on_error(error):
            if isinstance(error, AssertionError):
                broken(str(error) or "an assertion failed")
            else:
                failed.append(error)

        failed = []
        worker = explorer.start(said, traced=False)
        explorer.count -= 1  # it isn't one of the workers of the story
        worker.on_error = on_error
        explorer.finish()
        if failed:
            raise RuntimeError(f"your rule ended with an error of its own: {failed[0]!r}") from failed[0]

    def acting(action, message):
        def started(worker):
            result = action(message)

            def ended(_result):
                run.completed += 1
                run.acts += 1
                explorer.note(worker, "comes to its end")

            return then(result, ended)

        return started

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
        worker = begin(run, acting(action, Message(name, f"delivery-{count[0]}")))
        what = f", for {getattr(action, '__name__', 'an action').replace('<lambda>', 'a lambda')}" if len(actions) > 1 else ""
        explorer.note(worker, f"gets {name}{' again' if again else ''}{what}")
        return True

    judge("before anything happened")
    if run.broken:
        return
    turns(run, r.randint(3, 60), deliver, dying=0.1 if crashes else 0, passes=(1, 600, 90000))
    if not run.broken:
        judge("after this")


