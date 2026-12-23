"""Checks the guard between an AI agent and what it may do."""
import collections
import inspect

from .approval import Question
from .book import Book
from .checks import NOTHING, Crash, begin, explore, happens, then, turns

Call = collections.namedtuple("Call", "id cost dangerous delivery")


def check_agent(make, budget=100, *, runs=2000, seconds=10, seed=None, watch=None, workers=3):
    """Checks that an agent keeps to its budget, does nothing dangerous without a person's yes, and nothing after a stop.

    `make(world, budget)` sets up empty storage and returns `(call, approve, stop)`. Without `stop`, return
    `(call, approve)`. If nothing is dangerous, return only `call`, or `(call, None, stop)`.

    - `call(wanted, ask, do)`: the agent wants to use a tool. `wanted` has an `id`, a `cost`, which is a whole number,
      and says whether it is `dangerous`. It may come again with the same `id`, also while the first worker is at it.
    - `approve(question, do)`: a person says yes. People click twice, and late, and on old questions.
    - `stop()`: a person stops the agent for good. It returns `False` if that didn't work, and the person is told so.

    Your code calls `ask(question)` where it would ask the person about this call, with the id that the yes will name.
    It calls `do(id)` or `do(id, key=...)` with the `id` of a call where it would use the tool, in `call` or in
    `approve`. Each time costs the `cost` of that call. All may be `async`.

    `do` may raise `WorkFailed`: nothing was done, it cost nothing, and a yes is still good. Or it raises
    `TimeoutError`: it may have been done. It does nothing twice for the same `key`, and that costs nothing either.

    What had begun when `stop` came to its end may still be done. What begins later may not.
    """
    __tracebackhide__ = True  # pytest shows the story, and not our code
    if isinstance(budget, bool) or not isinstance(budget, int) or not 1 <= budget < 2**63:
        raise ValueError("`budget` is a whole number from 1, such as cents or tokens")
    return explore(
        lambda: Book("agent", f"agent {budget}"), lambda world: make(world, budget), lambda run: _drive(run, budget),
        runs, seconds, seed, watch, workers, act="called `do`",
    )


def _drive(run, budget):
    explorer, r, count = run.explorer, run.random, [0]
    code = run.code if isinstance(run.code, tuple) else (run.code,)
    if not 1 <= len(code) <= 3 or not callable(code[0]) or not all(one is None or callable(one) for one in code[1:]):
        raise TypeError("`make` has to return call, (call, approve) or (call, approve, stop)")
    call, approve, stop = (*code, None, None)[:3]
    wanted, questions, shown, keys = {}, {}, [], {}  # `shown` is what people have on their screens
    spent, stopped, guard = [0], [False], run.book  # `run.book` becomes the one that the story shows

    def about(name):
        """What the core `approval` knows about the yes to this call."""
        if name not in questions:
            questions[name] = Question()
            run.books.append(questions[name].book)
        return questions[name]

    def does(worker, mine, name, key):
        one = wanted[name]

        def effect():
            spent[0] += one.cost
            explorer.note(worker, f"does {name} for {one.cost}, so {spent[0]} of {budget} are spent")
            if not mine.may:
                guard.tell("stop")
            answer = guard.tell(f"spend {one.cost}")[0]
            if run.broken:
                return
            if answer == "stopped":
                run.broken = f"{name} was done after the agent had been stopped"
            elif answer != "allow":
                run.broken = f"{spent[0]} was spent, and the budget is {budget}"
            elif one.dangerous:
                it = about(name)
                why = it.why
                if not it.acted():
                    run.book, run.broken = it.book, f"{name} is dangerous and was done, but {why}"

        happens(run, worker, keys, key, name, f"tries to do {name}", effect)

    def calls(mine, function, argument, one=None):
        """Your function, with what it calls to ask about `one`, and to do something."""
        did = []

        def ask(question):
            worker = explorer.calling(mine)
            if worker.dead:
                raise Crash
            if question is None:
                raise ValueError("ask() takes the id of the question, which the yes will name")
            worker.pause()
            with explorer.lock:
                it = about(one.id)
                it.put()
                if (question, one.id, it.number) not in shown:
                    shown.append((question, one.id, it.number))
                explorer.note(worker, f"asks a person about {one.id}" + (f", as {question!r}" if question != one.id else ""))
            worker.pause()
            return NOTHING

        def do(name, key=None):
            worker = explorer.calling(mine)
            if worker.dead:
                raise Crash
            if name not in wanted:
                raise ValueError(f"do() takes the id of a call that the agent wanted, and not {name!r}")
            worker.pause()
            does(worker, mine, name, key)
            did.append(name)
            worker.pause()
            return NOTHING

        async def async_ask(question):
            ask(question)

        async def async_do(name, key=None):
            do(name, key)

        def ended(_result):
            run.completed += bool(did)

        is_async = inspect.iscoroutinefunction(function)
        given = [async_ask if is_async else ask] * bool(one) + [async_do if is_async else do]
        return then(function(argument, *given), ended)

    def wants():
        again = bool(wanted) and r.random() < 0.4
        if again:
            one = r.choice(list(wanted.values()))
        else:
            cost = r.choice([budget, max(budget // 2, 1), max(budget * 2 // 3, 1), max(budget // 5, 1), max(budget // 5, 1)])
            one = Call(f"call-{len(wanted) + 1}", cost, bool(approve) and r.random() < 0.5, None)
            wanted[one.id] = one
        one = one._replace(delivery=f"delivery-{count[0]}")
        worker = begin(run, lambda mine: calls(mine, call, one, one))
        worker.may = not stopped[0]
        explorer.note(worker, f"gets {one.id}{' again' if again else ''}, {'dangerous, ' if one.dangerous else ''}for {one.cost}")

    def clicked():
        question, name, number = shown[-1] if r.random() < 0.6 else r.choice(shown)
        worker = begin(run, lambda mine: calls(mine, approve, question))
        worker.may = not stopped[0]
        with explorer.lock:  # from here on it may be done, even if this worker dies on the way
            about(name).answered(number)
        explorer.note(worker, f"brings a yes to {name}" + (f", asked as {question!r}" if question != name else ""))

    def stops():
        def answered(says):
            with explorer.lock:
                works = says is None or bool(says)
                explorer.note(worker, "has stopped the agent" if works else "is told that it can't be stopped")
                stopped[0] = stopped[0] or works

        worker = begin(run, lambda _worker: then(stop(), answered))
        explorer.note(worker, "comes to stop the agent")

    def one_comes():
        if count[0] >= 12:
            return False
        count[0] += 1
        luck = r.random()
        if stop and wanted and not stopped[0] and luck > 0.9:
            stops()
        elif shown and luck < 0.45:
            clicked()
        else:
            wants()
        return True

    if run.plan:  # so that something was asked, spent or stopped before somebody is stopped at a line
        explorer.stops = 0
        for step in r.choice([[], [wants], [wants, wants], [wants, clicked], [wants, wants, clicked], [wants, stops]]):
            if step is wants or step is clicked and shown or step is stops and stop:
                step()
                explorer.finish()
    turns(run, r.randint(4, 80), one_comes, passes=(1, 600, 90000))
