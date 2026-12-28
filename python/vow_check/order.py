"""Checks code that fulfils an order once it is paid."""
import collections
import inspect

from .book import Book
from .checks import NOTHING, Crash, begin, explore, happens, then, turns
from .refund import Request

Payment = collections.namedtuple("Payment", "id amount delivery")


def check_order(make, due=100, *, runs=2000, seconds=10, seed=None, watch=None, workers=3):
    """Checks that an order is fulfilled once, only for its full price, and never if it was cancelled.

    `make(world, due)` sets up storage with one order that costs `due`, and returns `(pay, cancel)` or
    `(pay, cancel, refund)`. If it can't be cancelled, return only `pay`, or `(pay, None, refund)`.

    - `pay(payment, issue)`: the bank says that a payment has come, with an `id` and an `amount`. It may say so again,
      also while the first worker is at it. Another payment may come too, and one may be too small. Your code calls
      `issue()` or `issue(key=...)` where it would buy the tickets, or send the parcel.
    - `cancel()`: the customer doesn't want it any more. It returns `False` if it is too late, because it was paid.
    - `refund(request, send)`: somebody asks for money back, with an `id` and an `amount`, as in `check_refund`. It may
      come before the payment. Your code calls `send(amount)` or `send(amount, key=...)`.

    All may be `async`. `issue` and `send` may raise `WorkFailed`: nothing was done. Or they raise `TimeoutError`: it
    may have been done. They do nothing twice for the same `key`.
    """
    __tracebackhide__ = True  # pytest shows the story, and not our code
    if isinstance(due, bool) or not isinstance(due, int) or not 1 <= due < 2**63:
        raise ValueError("`due` is a whole number from 1, such as cents")
    return explore(
        lambda: Book("order", f"order {due}"), lambda world: make(world, due), lambda run: _drive(run, due),
        runs, seconds, seed, watch, workers, act="called `issue`",
    )


def _drive(run, due):
    explorer, r, count = run.explorer, run.random, [0]
    code = run.code if isinstance(run.code, tuple) else (run.code,)
    if not 1 <= len(code) <= 3 or not callable(code[0]) or not all(c is None or callable(c) for c in code):
        raise TypeError("`make` has to return pay, (pay, cancel) or (pay, cancel, refund)")
    pay, cancel, refund = (*code, None, None)[:3]
    # What comes back may depend on every payment. So where money goes back there is only one, and the sums are clear.
    with_refunds = refund is not None and r.random() < 0.5
    keys, sent_keys, payments, requests, full = {}, {}, [], [], []  # `full` are the payments of the whole price
    issued, cancelled = [False], [False]
    money, went, asked = Book("order", f"order {due}"), [], {}
    run.books.append(money)

    def wrong(book, words):
        if not run.broken:
            run.book, run.broken = book, words

    def issues(worker, payment, key):
        def effect():
            explorer.note(worker, "issues the order")
            # It may finish what a dead worker left, so any payment of the whole price will do.
            paid = payment if payment.amount == due or not full else full[0]
            if run.tell(f"pay {paid.id.split('-')[1]} {paid.amount}")[0] == "issue":
                issued[0] = True
            elif issued[0]:
                wrong(run.book, "The order was issued twice")
            elif cancelled[0]:
                wrong(run.book, "The order was issued after it had been cancelled")
            else:
                wrong(run.book, f"The order was issued for {paid.amount}, and it costs {due}")

        happens(run, worker, keys, key, "the order", "tries to issue the order", effect)

    def sends(worker, request, amount, key):
        def effect():
            explorer.note(worker, f"has the bank send {amount} back for {request.id}")
            if full and not money.commands:
                money.tell(f"pay 1 {due}")
            for_it = asked[request.id].tell(f"take {amount}")
            if money.tell(f"refund {len(went) + 1} {amount}")[0] != "send_back":
                wrong(money, f"{sum(went) + amount} went back, and only {due} was paid" if full else
                      f"{amount} went back, and nothing had been paid")
            elif for_it[0] != "given":
                wrong(asked[request.id], f"More went back for {request.id} than the {request.amount} it asked for")
            went.append(amount)

        happens(run, worker, sent_keys, key, f"{amount} back", f"asks the bank to send {amount} back", effect)

    def calling(function, thing, what):
        """A worker that runs `function` for a payment or a request, and may call `what` on the way."""
        def action(mine):
            called = []

            def call(*arguments, key=None):
                worker = explorer.calling(mine)
                if worker.dead:
                    raise Crash
                worker.pause()
                what(worker, thing, *arguments, key)
                called.append(True)
                worker.pause()
                return NOTHING

            def issue(key=None):
                return call(key=key)

            def send(amount, key=None):
                if isinstance(amount, bool) or amount != int(amount) or amount <= 0:
                    raise ValueError(f"send() takes a whole amount above zero, and not {amount!r}")
                return call(int(amount), key=key)

            async def async_issue(key=None):
                issue(key)

            async def async_send(amount, key=None):
                send(amount, key)

            def ended(_result):
                run.completed += bool(called)

            plain, waits = (issue, async_issue) if what is issues else (send, async_send)
            return then(function(thing, waits if inspect.iscoroutinefunction(function) else plain), ended)

        return action

    def pays():
        again = bool(payments) and (with_refunds or r.random() < 0.7)
        if again:
            name, amount = r.choice(payments)
        else:
            # One payment at most is too small, since two of them may add up to the price.
            small = due > 1 and not with_refunds and r.random() < 0.3 and len(full) == len(payments)
            name, amount = f"payment-{len(payments) + 1}", max(due // 2, 1) if small else due
            payments.append((name, amount))
        payment = Payment(name, amount, f"delivery-{count[0]}")
        if amount == due and not again:
            full.append(payment)
        worker = begin(run, calling(pay, payment, issues))
        explorer.note(worker, f"hears of {name}{' again' if again else ''}, of {amount}")

    def cancels():
        def answered(says):
            with explorer.lock:
                works = says is None or bool(says)
                explorer.note(worker, "has cancelled the order" if works else "is told that it can't be cancelled")
                if works and not went:  # once money went back, the order may well count as cancelled
                    cancelled[0] = True
                    if run.tell("cancel")[0] == "refused":
                        wrong(run.book, "The order was cancelled, though it had been issued")

        worker = begin(run, lambda _worker: then(cancel(), answered))
        explorer.note(worker, "comes to cancel the order")

    def refunds():
        again = bool(requests) and r.random() < 0.6
        if again:
            name, amount = r.choice(requests)
        else:
            name, amount = f"request-{len(requests) + 1}", r.choice([due, max(due // 2, 1), max(due * 2 // 3, 1)])
            requests.append((name, amount))
            asked[name] = Book("stock", f"stock {amount}")
            run.books.append(asked[name])
        worker = begin(run, calling(refund, Request(name, amount, f"delivery-{count[0]}"), sends))
        explorer.note(worker, f"gets {name}{' again' if again else ''}, for {amount} back")

    def one_comes():
        if count[0] >= 10:
            return False
        count[0] += 1
        luck = r.random()
        if with_refunds and luck < 0.45:
            refunds()
        elif cancel and luck > 0.75:
            cancels()
        else:
            pays()
        return True

    if run.plan:  # so that it was paid, cancelled or paid back before somebody is stopped
        explorer.stops = 0
        for step in r.choice([[], [], [pays], [cancels], [pays, refunds]]):
            if step is pays or step is cancels and cancel or step is refunds and with_refunds:
                count[0] += 1
                step()
                explorer.finish()
    turns(run, r.randint(4, 70), one_comes, passes=(1, 600, 90000))
