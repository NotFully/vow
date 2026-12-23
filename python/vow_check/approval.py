"""Checks code that does something only after a person said yes."""
import inspect

from .book import Book
from .checks import NOTHING, Crash, Message, Silence, WorkFailed, begin, explore, then, turns


def check_approval(make, *, runs=2000, seconds=10, seed=None, watch=None, workers=3):
    """Checks that an action needs a yes each time: a payout, a deployment, a tool that an agent calls.

    `make(world)` sets up empty storage and returns `(run, approve)`, or `(run, approve, revoke)` if a question can be
    called off, or answered with no.

    - `run(message, ask, act)`: somebody wants it done. A message may come again, with the same `id`.
    - `approve(question, act)`: a person says yes. People click twice, and late, and on old questions.
    - `revoke(question)`: says with something true that it is off, and with something false that it is too late.

    Your code calls `ask(question)` where it would ask the person, with the id that the yes will name. It calls
    `act(question)` or `act(question, key=...)` where it would do it, in `run` or in `approve`. All may be `async`.

    `act` may raise `WorkFailed`: nothing was done, and the yes is still good. Or it raises `TimeoutError`: it may have
    been done. It does nothing twice for the same `key`.
    """
    __tracebackhide__ = True  # pytest shows the story, and not our code
    return explore(lambda: None, make, _drive, runs, seconds, seed, watch, workers, act="called `act`")


class _Question:
    """What the core knows about one question. If it is put again after it was used up or called off, it has a new
    number there, and a yes that a person gave before doesn't count for it."""

    def __init__(self):
        self.book, self.number, self.asked = Book("approval", "approval"), 0, 0
        self.open, self.why = False, "nobody was asked"

    def put(self):
        self.asked += 1
        if not self.open:
            self.number, self.open, self.why = self.book.tell("run")[1], True, "nobody had said yes"

    def answered(self, number):
        self.book.tell(f"approve {number}")

    def acted(self):
        """Whether it was allowed."""
        allowed = self.book.tell("run")[0] == "execute"
        if allowed:
            self.open, self.why = False, "its yes was used up"
        return allowed

    def revoked(self, asked):
        """`asked` is how often it had been put when the calling off began. If it was put again since, nobody can tell
        which of the two came first."""
        if self.asked == asked:
            self.book.tell("revoke")
            self.open, self.why = False, "it had been called off"


def _drive(run):
    explorer, r, seen, count = run.explorer, run.random, [], [0]
    questions, shown, keys, offs = {}, [], {}, set()  # `shown` is what people have on their screens
    if not isinstance(run.code, tuple) or len(run.code) not in (2, 3) or not all(map(callable, run.code)):
        raise TypeError("`make` has to return (run, approve) or (run, approve, revoke)")
    wants, approve, revoke = (*run.code, None)[:3]

    def known(question):
        if question not in questions:
            questions[question] = _Question()
            run.books.append(questions[question].book)
        return questions[question]

    def does(worker, question, key):
        """The world's side of the action."""
        luck = worker.random.random()
        with explorer.lock:
            if luck < 0.1 and (key is None or key not in keys):
                explorer.note(worker, f"tries to do it for {question!r}, and it fails")
                raise WorkFailed("the checker let this fail, and nothing was done")
            if key is not None and key in keys:
                if keys[key] != question:
                    raise ValueError(f"the key {key!r} was used for the question {keys[key]!r}, and now for {question!r}")
                explorer.note(worker, f"does it again with the key {key!r}, and nothing more happens")
            else:
                if key is not None:
                    keys[key] = question
                it = known(question)
                why, run.acts = it.why, run.acts + 1
                explorer.note(worker, f"does it for {question!r}")
                if not it.acted() and not run.broken:
                    run.book, run.broken = it.book, f"It was done for the question {question!r}, but {why}"
            if luck > 0.9:
                explorer.note(worker, "hears nothing back")
                raise Silence("no answer came in time")

    def calls(mine, function, *arguments, asks=False):
        """Your function, with what it calls to ask and to act."""
        acted = []

        def ask(question):
            worker = explorer.calling(mine)
            if worker.dead:
                raise Crash
            if question is None:
                raise ValueError("ask() takes the id of the question, which the yes will name")
            worker.pause()
            with explorer.lock:
                it = known(question)
                it.put()
                if (question, it.number) not in shown:
                    shown.append((question, it.number))
                explorer.note(worker, f"asks a person {question!r}")
            worker.pause()
            return NOTHING

        def act(question, key=None):
            worker = explorer.calling(mine)
            if worker.dead:
                raise Crash
            worker.pause()
            does(worker, question, key)
            acted.append(question)
            worker.pause()
            return NOTHING

        async def async_ask(question):
            ask(question)

        async def async_act(question, key=None):
            act(question, key)

        def ended(_result):
            run.completed += bool(acted)

        late = inspect.iscoroutinefunction(function)
        given = [async_ask if late else ask] * asks + [async_act if late else act]
        return then(function(*arguments, *given), ended)

    def calling_off(question):
        def action(worker):
            asked = known(question).asked

            def answered(yes):
                with explorer.lock:
                    explorer.note(worker, "is told that it's off" if yes else "is told that it's too late")
                    if yes:
                        known(question).revoked(asked)

            return then(revoke(question), answered)

        return action

    def wanted():
        again = bool(seen) and r.random() < 0.7
        if not again:
            seen.append(f"message-{len(seen) + 1}")
        name = r.choice(seen) if again else seen[-1]
        message = Message(name, f"delivery-{count[0]}")
        worker = begin(run, lambda mine: calls(mine, wants, message, asks=True))
        explorer.note(worker, f"gets {name}{' again' if again else ''}")

    def clicked():
        question, number = shown[-1] if r.random() < 0.6 else r.choice(shown)

        def action(mine):
            return calls(mine, approve, question)

        with explorer.lock:  # from here on it may be done, even if this worker dies on the way
            known(question).answered(number)
        explorer.note(begin(run, action), f"brings a yes to {question!r}")

    def one_comes():
        if count[0] >= 12:
            return False
        count[0] += 1
        luck = r.random()
        if not shown or luck < 0.4:
            wanted()
        elif revoke and luck > 0.85 and set(shown) - offs:
            question, number = r.choice([one for one in shown if one not in offs])
            offs.add((question, number))
            explorer.note(begin(run, calling_off(question)), f"calls {question!r} off")
        else:
            clicked()
        return True

    if run.plan:  # so that there is a question, and often a yes, before somebody is stopped
        explorer.stops = 0
        for step in [wanted, clicked][:r.choice([0, 1, 1, 2, 2])]:
            if step is wanted or shown:
                step()
                explorer.finish()
    turns(run, r.randint(4, 80), one_comes, passes=(1, 600, 90000))
