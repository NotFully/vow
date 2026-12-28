# Checking your own code

`vow-check` finds out whether your code survives crashes, repeats and races. It runs a few workers on it, stops them at any line and before database queries, lets them die, and repeats messages. Then either a calm run of your own code is the judge, and you write no rules, or a [proved](../README.md) core is, for money, bookings and jobs. You don't need Rattle for this, or a compiler.

```sh
pip install vow-check
vow-check                # a demo
vow-check log jobs.jsonl # checks what really happened
```

**Contents:** [Any handler](#any-handler) · [Real processes](#real-processes) · [Cut connections](#cut-connections) · [Celery and SQS](#celery-and-sqs) · [What must not happen twice](#what-must-not-happen-twice) · [What there is only so much of](#what-there-is-only-so-much-of) · [Refunds](#refunds) · [Orders](#orders) · [Bookings](#bookings) · [Approvals](#approvals) · [Subscriptions](#subscriptions) · [Agents](#agents) · [A rule of your own](#a-rule-of-your-own) · [Logs](#logs) · [Reading the story](#reading-the-story) · [Leases and clocks](#leases-and-clocks) · [A library you rely on](#a-library-you-rely-on) · [Options](#options) · [What it can't see](#what-it-cant-see)

| You have | Take |
|---|---|
| A handler or a request that changes your storage | `check_handler` |
| An effect outside your storage: an email, a call to a bank or a model | `check_job`, `check_refund` |
| An order that is fulfilled once it is paid | `check_order` |
| Something that only one may have, or that there is only so much of | `check_booking`, `check_limit` |
| Something that is done only after a person said yes | `check_approval` |
| A subscription that charges for each period | `check_subscription` |
| An AI agent with a budget, dangerous tools or a stop button | `check_agent` |
| A rule that must always hold | `check_rule` |

## Any handler

```python
from vow_check import check_handler

def test_payments_survive_anything():
    def make(world):
        path = world.folder / "shop.db"
        wallet.set_up(path)                                    # empty storage, new for each run
        handle = lambda message: wallet.top_up(path, message.id)   # your code
        state = lambda: wallet.balances(path)                  # what your storage holds
        return handle, state

    check_handler(make)
```

```text
The end is one that no calm run gives.
  It is           [(200,)]
  One at a time:  [(100,)]

  1. worker 1 gets message-1
  2. worker 2 gets message-1 again
  3. worker 1 stands still
       at wallet.py:19  `db.execute("UPDATE wallet SET balance = balance + 100")`
  4. worker 2 comes to its end
  5. worker 1 ends with IntegrityError: UNIQUE constraint failed: seen.id
```

A few messages come, some of them twice and at once, and workers die on the way. What failed comes again some hours later, as a queue would bring it. In the end `state()` has to be the same as after a calm run, where each of these messages comes once, one after the other. Any order of them will do.

- `make` returns `(handler, state)`, or `([deposit, withdraw], state)` for several. Each takes a `message` with an `id`, which stays the same when the message comes again.
- **A handler that returns has dealt with its message.** If it raises an error or returns `False`, the message comes again after 2 hours, 2 more, and 6 more. Any other answer counts as done, also one like `{"status": 409}`, so let the test turn that into `False`.
- **`state()` returns plain data that `==` can compare**: rows, numbers, dicts. Sort the rows, and leave out times, random ids, and ids that the database counts up, since a race may change those without any harm. The checker compares two calm runs first, and says so if they differ.
- Messages come again up to about ten hours later. Code that forgets sooner what it has seen looks broken here, and it is, if your queue can be as late.
- Open a connection for each call. One `:memory:` connection that all workers share mixes up their transactions.
- Give it what matters to your users, and not the notes of your code, such as a table of attempts.
- It compares your code with itself. If a calm run is wrong, nobody notices. No proved core takes part.

For a request to a web page, which nobody repeats, pass `repeats=False`. Then each comes once, and one that died, raised or returned `False` must have done all or nothing. Raise or return `False` for "sold out" or "try again" as well. With `crashes=False` too, only races are left.

```python
check_handler(make, repeats=False, crashes=False)     # does it lose updates when two come at once?
```

## Real processes

Workers are threads by default, and their death is an exception. That is fast, but `with` and `finally` still clean up after it, and all of them share one memory. With `processes=True` each worker is a process of its own, and dies by a real `kill -9`:

```python
check_handler(make, processes=True)
```

This finds two mistakes that threads hide:

- **What `with` would have cleaned up**: a lock file, or a row that says "busy", often made by a library. After a `kill -9` it stays, and nobody gets in any more.
- **What only one process can see**: a `threading.Lock`, or a set of what was done, when your service runs in several processes.

It works for `check_handler` and `check_rule`, not on Windows, which has no `fork`. It is tested on Linux and macOS. It takes about three times as long for each run.

- Workers begin as copies (`fork`) of your test. **Open connections, pools and executors inside the handler**, and not in `make`, since copies can't share them.
- **Storage has to be outside the memory**: a file, a database, a server. What a worker changes in a variable is gone when it ends, and `state()` doesn't see it.
- What `state()` returns has to be something that `pickle` takes.
- Programs that a worker started die with it. Threads that it started end when the handler returns.
- What workers print is shown, but pytest's `capsys` doesn't see it. `capfd` does.

## Cut connections

Say that your code sends `COMMIT` and gets an error, since the connection broke. Was the payment saved? If the request was lost, no. If only the answer was, yes. Your code can't tell the two apart, and if it simply tries again, somebody pays twice.

`world.proxy` gives your database or service a second address. Whoever connects there reaches the real one, and now and then loses the connection, in both ways: before a request arrives, or after it was carried out and before the answer.

### Postgres

```python
import psycopg
from vow_check import check_handler

DB = "localhost:5432"  # a database for tests: this empties its tables

def test_payments_survive_a_lost_connection():
    def make(world):
        with psycopg.connect(f"postgresql://postgres:secret@{DB}/test") as db:
            db.execute("TRUNCATE payments")
        url = f"postgresql://postgres:secret@{world.proxy(DB)}/test"

        def state():
            with psycopg.connect(f"postgresql://postgres:secret@{DB}/test") as db:
                return db.execute("SELECT order_id, amount FROM payments ORDER BY 1, 2").fetchall()

        return lambda message: pay(url, message.id), state

    check_handler(make)
```

If `pay` does its transaction again after an `OperationalError`, and nothing in the table says that it was done, the story has a line like this:

```text
  6. worker 3 loses the connection to localhost:5432, when `COMMIT` is done but not yet answered
```

What helps is a unique key, such as the id of the message, saved in the same transaction. Then the second try finds it.

A Postgres that needn't survive a power cut answers much faster, so more runs fit into the time:

```sh
docker run --rm -p 5432:5432 -e POSTGRES_PASSWORD=secret --tmpfs /var/lib/postgresql/data postgres:17 -c fsync=off
```

### Redis

```python
def make(world):
    direct = redis.Redis(host="localhost", port=6379)
    direct.flushdb()  # a Redis for tests
    there = world.proxy("localhost:6379")

    def count(message):
        with redis.Redis(host=there.host, port=there.port) as client:
            client.incr("orders")

    return count, lambda: int(direct.get("orders") or 0)

check_handler(make, repeats=False, crashes=False)
```

This fails, although `count` never tries again: **redis-py does it by itself** when it loses the connection (seen with version 8.2.1), and `INCR` counts twice. `SET` doesn't mind that. For a counter, let a Lua script note the id of the message and count in one step, or turn the retries off and decide yourself.

### What to know

- Call `world.proxy` in `make`, once for each service. It takes `"host:port"` and returns `"127.0.0.1:port"`, which also has a `host` and a `port`. Every check takes it, with threads and with `processes=True`.
- It passes on plain bytes over TCP, so it works for HTTP and most else as well, and for async clients. It is tested with psycopg, asyncpg, redis-py, `redis.asyncio` and `http.client`. With TLS, the client may complain that the name of the host is another one.
- Only the messages are disturbed. While `make` and `state()` run, and when failed messages come again in the end, no connection is cut.
- A request is whatever the client sends until the next answer. So logging in to Postgres counts as a few requests, and those connections are cut too.
- `crashes=False` doesn't turn it off. Leave the proxy out for that.
- With `repeats=False`, a request that ended with an error may have been carried out or not. Both are fine, but not half of it, and not twice.
- `report.cuts` says how many connections were cut. If nothing went through the proxy, the check says so and fails.

## Celery and SQS

You don't need a broker or an AWS account for this. What a queue does to your code is bring a message twice, late, or to two workers at once, and the checker does that itself.

### Celery

```python
from vow_check import check_handler
from shop.tasks import order

def test_an_order_is_saved_once():
    def make(world):
        path = str(world.folder / "shop.db")
        set_up(path)

        def handle(message):
            order.apply((path, "tea"), task_id=message.id, throw=True)

        return handle, lambda: orders(path)

    check_handler(make)
```

`apply` runs the task right here, and `throw=True` lets its error out, so that the checker sees it. `task_id=message.id` matters: a task that comes again keeps its id, so `self.request.id` is what your code can remember it by.

- **By default Celery forgets a task as soon as a worker takes it**, so if that worker dies, the task is lost. For a task to come again, as it does here, set `acks_late=True`, and also `reject_on_worker_lost=True` for the case when a process of the pool is killed.
- **A task that raised an error doesn't come again by itself**, even with `acks_late`. For that you need `autoretry_for` or `self.retry`. Here it always comes again, so the checker won't notice if you forgot them.
- With `throw=True` a retry comes out as an error too. The checker then brings the task again hours later, with the same id and with `self.request.retries` at 0. If your code relies on that number, use `apply(..., throw=False)` and return `not result.failed()`: then Celery does all the retries at once.
- `delay` and `apply_async` inside a task still go to your broker. In a test, set `task_always_eager`, or replace them.

### SQS

An SQS consumer is a function that takes a dict, so give it one. This Lambda function gets two messages at a time and reports the ones that failed:

```python
def make(world):
    path = str(world.folder / "shop.db")
    set_up(path)

    def handle(message):
        records = [{"messageId": f"{message.id}-{n}", "receiptHandle": f"{message.delivery}-{n}", "body": f"item {n}"}
                   for n in (1, 2)]
        return not on_sqs({"Records": records}, None)["batchItemFailures"]

    return handle, lambda: orders(path)

check_handler(make)
```

- **`False` means that the messages come again.** Here both do, even if only one failed. SQS may do that too.
- Without `ReportBatchItemFailures`, let the error out and return nothing.
- If you poll the queue yourself, call the code that handles one message, and leave `delete_message` out: a handler that returns has dealt with its message. The checker still tries what SQS can do: bring a message again after you deleted it, or while you are still working on it because the visibility timeout ran out.
- `messageId` stays the same when SQS brings a message again. If the sender sent it twice, the two have different ids, so remember something of your own instead, such as the order number.
- A FIFO queue drops a message that was sent twice only within 5 minutes, and it still brings a message again if it wasn't deleted in time.

For an effect outside your storage, such as an email, use [`check_job`](#what-must-not-happen-twice) with the same `handle`.

## What must not happen twice

Say that this handler sends a receipt:

```python
def handle(path, order_id, send):
    db = connect(path)
    if db.execute("SELECT 1 FROM sent WHERE order_id = ?", (order_id,)).fetchone():
        return
    send(order_id)
    db.execute("INSERT INTO sent VALUES (?)", (order_id,))
```

The test sets up fresh storage in `make`, and returns a function that handles one message of the queue. It calls `work` where your code would do the thing that must not happen twice.

```python
from vow_check import check_job
from shop.mailer import handle

def test_a_receipt_goes_out_once():
    def make(world):
        return lambda message, work: handle(world.folder / "shop.db", "order-1", send=work)

    check_job(make)
```

```text
vow_check.checks.Broken: The work was done twice at once.

  1. worker 1 gets message-1
  2. worker 1 does the work, try 1
       at mailer.py:15  `send(order_id)`
  3. worker 2 gets message-2
  4. worker 2 does the work AGAIN
       at mailer.py:15  `send(order_id)`

To see it again, pass seed=125
```

- **Every message is about the same job.** That's why the test above always says `order-1`.
- `message.id` stays the same when the queue gives a message once more, and also when it gives it to a second worker while the first is still alive. Queues do that when a worker loses touch with them.
- `message.delivery` is new each time, like the receipt handle of SQS.
- `work` takes any arguments, and may raise `WorkFailed`, as a call to a bank can. If `deliver` is `async`, then so is `work`.
- If your code finds its client in a global, put `work` there: `monkeypatch.setattr(mailer, "send", work)` inside `deliver` is fine.
- `world.folder` is an empty folder, new for each run. On Linux it is in memory if there is room, since disks are slow at making databases. Set `TMPDIR` to have it elsewhere. For Postgres or Redis, empty your tables in `make`.

## What there is only so much of

```python
from vow_check import check_limit

def test_no_more_coupons_than_there_are():
    def make(world, limit):
        shop = Shop(world.folder / "shop.db", coupons=limit)
        return shop.take                   # says yes with something true
        # return shop.take, shop.give_back   if they can come back

    check_limit(make, 3)
```

## Refunds

No more may go back than was paid, and for each request no more than it asks for.

```python
from vow_check import check_refund

def test_no_money_goes_back_twice():
    def make(world, paid):
        shop = Shop(world.folder / "shop.db", paid=paid)
        return lambda request, send: shop.refund(request.id, request.amount, bank=send)

    check_refund(make, paid=100)
```

`send(amount)` stands for the bank. It may raise `WorkFailed`: the bank refused, and no money went. Or it raises `TimeoutError`: the bank said nothing, and the money may have gone. With `send(amount, key=...)` it sends nothing twice for the same key, as banks and payment providers with idempotency keys do. Whatever is sent counts for the request at hand. The same request may come again, and all of them together may ask for more than was paid.

## Orders

A customer pays, the bank tells you so, and you send the parcel or issue the licence. That may happen once, only for the full price, and not if the order was cancelled.

```python
from vow_check import check_order

def test_an_order_is_sent_once():
    def make(world, due):
        shop = Shop(world.folder / "shop.db", price=due)

        def pay(payment, issue):                       # the bank says that a payment has come
            shop.paid(payment.id, payment.amount, send=issue)

        def refund(request, send):                     # somebody asks for money back
            shop.refund(request.id, request.amount, bank=send)

        return pay, shop.cancel, refund                # or only `pay`, `(pay, cancel)`, `(pay, None, refund)`

    check_order(make, due=100)
```

- The bank may tell of the same payment again, also while the first worker is at it. A second payment with another `id` may come too, and a payment may be too small. Payments that are too small aren't added up.
- Call `issue()` where you would send the parcel. It may raise `WorkFailed`: nothing was sent. If it raises `TimeoutError`, it may have been sent. If the other side takes an idempotency key, pass `key=...`, and it does nothing twice for the same key.
- `cancel()` returns `False` if it is too late, because the order was paid. Returning nothing means that it is cancelled, and then it may not be issued any more, nor may it have been issued before.
- `refund(request, send)` is as in [`check_refund`](#refunds), and a request may also come before the payment. Runs with refunds have only one payment, so that it is clear how much may go back.

An order that was paid and never issued isn't reported, and neither is a payment that nobody gave back.

## Bookings

Two customers must never be told that the same thing is theirs: a seat, a table, a username.

```python
from vow_check import check_booking

def test_a_seat_has_one_owner():
    def make(world):
        hall = Hall(world.folder / "hall.db", clock=world.clock)
        return hall.hold, hall.confirm, hall.cancel     # each takes the name of a customer

    check_booking(make, hold_for=600)
```

`hold` and `confirm` say yes with something true. `hold_for` says for how many seconds a hold is good. If there are no holds, leave it out and return `book`, or `(book, cancel)`. Confirming after the hold has ended is fine as long as nobody else has been told yes. A yes to somebody who already holds it doesn't have to make the hold longer. Each customer waits for an answer before asking for anything else, so two clicks of the same customer at once aren't tried.

## Approvals

An agent wants to call a tool, or a service wants to pay out, and a person has to say yes first. One yes allows it once: not twice if the person clicks twice, not for another question, and not after it was called off.

```python
from vow_check import check_approval

def test_nothing_is_paid_without_a_yes():
    def make(world):
        desk = Desk(world.folder / "desk.db")

        def run(message, ask, act):                    # somebody wants it done
            desk.request(message.id, ask=ask, pay=act)

        def approve(question, act):                    # a person says yes
            desk.approve(question, pay=act)

        return run, approve, desk.revoke               # `revoke` may be left out

    check_approval(make)
```

- Call `ask(question)` where you would send the question, with the id that the yes will name.
- Call `act(question)` where you would do it, in `run` or in `approve`. It may raise `WorkFailed`: nothing was done, and the yes is still good. If it raises `TimeoutError`, it may have been done. If the other side takes an idempotency key, pass `key=...`, and it does nothing twice for the same key.
- `revoke(question)` returns something true if it is off, and something false if it is too late. Use it for a "no" as well.

The checker clicks twice, clicks late, clicks on old questions, and lets workers die between the yes and the action. An action that was approved and never done isn't reported. If a question is asked again after it was used or called off, it needs a new yes. A click on the old question doesn't count as a yes to the new one, but your code gets only the id and can't tell the two apart. So give each new question an id of its own.

## Subscriptions

A scheduler says that a new period has begun, and your code charges for it. No period may be charged twice, and nothing may be charged once the customer has cancelled.

```python
from vow_check import check_subscription

def test_each_month_is_charged_once():
    def make(world):
        plan = Plan(world.folder / "plan.db")

        def due(period, charge):                       # the scheduler says that it has begun
            plan.renew(period, pay=charge)

        return due, plan.cancel, plan.resume           # without `resume`: `due, cancel`, or only `due`

    check_subscription(make)
```

- Periods are the numbers 1, 2, 3 and so on. The scheduler may name one again, twice at once, or late, after the next one.
- Call `charge(period)` where you would take the money. It may raise `WorkFailed`: nothing was taken. If it raises `TimeoutError`, it may have been taken. If the other side takes an idempotency key, pass `key=...`, and it takes nothing twice for the same key.
- `cancel()` returns `False` if it didn't work, for example because a charge is under way. Returning nothing means that it did.

A `due` that had begun before `cancel` came to its end may still charge, since nobody can tell which came first. One that begins later may not, even if it only finishes what a dead worker left. A period that is never charged isn't reported.

## Agents

An AI agent asks for tools, and your code decides. All that it does stays within a budget, a dangerous call needs a person's yes, and after a stop nothing more happens.

```python
from vow_check import check_agent

def test_the_agent_is_guarded():
    def make(world, budget):
        guard = Guard(world.folder / "guard.db", budget)

        def call(wanted, ask, do):                     # the agent wants to use a tool
            guard.call(wanted.id, wanted.cost, wanted.dangerous, ask=ask, run=do)

        def approve(question, do):                     # a person says yes
            guard.approve(question, run=do)

        return call, approve, guard.stop               # or only `call`, `(call, approve)`, `(call, None, stop)`

    check_agent(make, budget=100)
```

- `wanted` has an `id`, a `cost` and `dangerous`. The same call may come again. Without `approve`, nothing is dangerous.
- Call `ask(question)` where you would ask a person about this call, with the id that the yes will name. The yes counts for this call and for no other, so give each question an id of its own, such as the id of the call.
- Call `do(id)` with the id of the call where you would use the tool. Each time costs the `cost` of the call. If it raises `WorkFailed`, nothing was done and it cost nothing. If it raises `TimeoutError`, it may have been done. With `key=...` it does nothing twice for the same key.
- `stop()` returns `False` if it didn't work. Returning nothing means that it did. What had begun before that may still be done.

The model itself isn't tested here, only the code between it and the tools. Two proved cores are the judges: `agent` for the budget and the stop, and `approval` for the yes.

## A rule of your own

For anything else, write the rule yourself. The checker still brings the crashes, the races and the repeated messages.

```python
from vow_check import check_rule

def test_no_money_appears_or_gets_lost():
    def make(world):
        bank = Bank(world.folder / "bank.db", ann=100, bob=0)
        def rule():
            assert bank.total() == 100
        return [bank.pay_bob, bank.pay_ann], rule       # each takes a message with an `id`

    check_rule(make)
```

The rule is asked when nobody is at work, also after a worker has died. If yours may be broken for a while after a crash, pass `crashes=False`. No proved core takes part here. Your rule is the judge.

## Logs

The checks above run your code in a test. `vow-check log` looks at what has already happened, in any language:

```sh
vow-check log events.jsonl
```

```text
4 events about 2 keys: 1 broken, says the proved core.

  payment-7: 120 is taken, and only 100 was there (line 4)
```

The log has one JSON object on each line, or it is CSV with the names on top. Other fields are ignored.

```json
{"key": "report-1", "event": "start", "by": "worker-3", "at": "2026-01-01T10:00:00Z"}
{"key": "payment-7", "event": "add", "amount": 100}
```

| Events | Fields besides `key` | What is broken |
|---|---|---|
| `start`, `done`, `failed` | `by`, if you know which worker or delivery it was | A job ran twice at once, again after it was done, or more often than `--limit` |
| `add`, `take` | `amount`, and `id` of a refund or an order if there is one | More was taken than there was, or the same `id` was taken twice |
| `hold`, `confirm`, `cancel` | `by` is the customer. If there are holds, `at` everywhere and `until` for each `hold` | Two customers had it at once |

- Events count in the order of the log. If every event of a key has `at`, that decides: seconds, or a time such as `2026-01-01T10:00:00Z` (UTC, if it doesn't say). Clocks of different computers may disagree, and then an overlap of a moment may be none.
- Log what happened, and not what was tried: a `take` when the money went, a `hold` when the customer was told yes.
- Of a job, only another `start` counts as doing it again. A second `done` doesn't.
- A try without an end may have crashed. If another one starts later, that is listed apart, and isn't counted as broken.
- It ends with 0 if all is fine, 1 if something is broken, and 2 if it can't read the log. It never skips a line that it doesn't understand.

Most databases can write such a file. For Postgres:

```sh
psql -c "COPY (SELECT payment_id AS key, 'take' AS event, amount, id, created_at AS at FROM refunds
  UNION ALL SELECT id, 'add', amount, NULL, paid_at FROM payments) TO STDOUT CSV HEADER" > events.csv
vow-check log events.csv
```

In Python, `check_log(events, limit=3)` takes dicts and returns a report with `findings`.

## Reading the story

The story is the shortest one that it found, and turns that the bug doesn't need are left out. `stands still` says where a worker was stopped while the others went on, and that is often the line to look at. `seed=` brings the same run back. It is a number, or text such as `'3-dies-7'`: in story 3, the first worker dies at its 7th stop. In `'3-unanswered-2'` its 2nd request through a [proxy](#cut-connections) is carried out, and the answer is lost. `'216-without-3.7-9'` is run 216, which is up to chance, without its turns 3 and 7 to 9. A seed belongs to the version of vow-check that gave it. Threads and databases have a will of their own, so the seed is tried up to five times. If it was a matter of milliseconds, the story says so.

| It says | It means |
|---|---|
| no calm run gives | What your storage holds in the end isn't what these messages leave one at a time (`check_handler`) |
| twice at once | A second worker did the work while the first was still at it |
| again after the job was done | Your code returned normally after the work, and later did it once more |
| more often than the limit allows | You passed `limit`, and there were more tries |
| went back for … | A request got more than it asked for, or all of them more than was paid (`check_refund`) |
| was issued twice, was issued after …, was issued for … | An order was fulfilled again, after it had been cancelled, or for less than its price (`check_order`) |
| went back, and only … was paid | More money went back than came for the order, or it went back before any came (`check_order`) |
| was told yes while it is …'s | Two customers have it (`check_booking`) |
| was done for the question …, but … | There was no yes for it, the yes was used up, or it had been called off (`check_approval`) |
| was charged twice, was charged after … | A period cost money more than once, or after a cancellation (`check_subscription`) |
| was spent, and the budget is … | All that the agent did costs more than it may spend (`check_agent`) |
| is dangerous and was done, but … | There was no yes for this call, or it was used up (`check_agent`) |
| was done after the agent had been stopped | It began after `stop` had come to its end (`check_agent`) |
| got stuck | With `must_finish`: the work never went well, and nobody does it any more |

A try that crashed may be repeated. Between the work and noting it, a worker can always die, and then somebody has to do it again. Only the other side can prevent that, if it takes an idempotency key.

## Leases and clocks

Let your code take the time from `world.clock`. It works like `time.time`, and the checker moves it on by minutes or days when nobody is at work. `check_handler`, `check_refund`, `check_booking` and `check_rule` also let time pass while a worker stands still, as a process that hangs for a while does. With the real time, a lease never ends during a test, and what happens afterwards is never tested.

```python
handle(..., now=world.clock)                                  # if your code takes a clock
monkeypatch.setattr(mailer.time, "time", world.clock)          # if it doesn't
```

`world.sleep` waits on that clock, and not for real. Pauses between retries go faster with it, and a sleep of more than 30 real seconds looks like a hang. If code polls with `time.sleep`, few runs fit into the time. But each `world.sleep` moves the clock for everybody, so somebody who polls long enough outlasts the lease of a worker who is still at it.

A lease that is shorter than the work lets a second worker in. To test that, say how many seconds the work can take: `check_job(make, work_takes=600)`. If a thread of yours renews the lease, leave `work_takes` out, since it can't keep up with this clock.

## A library you rely on

Your code may be right and still break because of a lock or a queue that it uses. By default, workers stop only in your own files, so put the library in `watch` too:

```python
import diskcache, sys
from vow_check import check_job

def test_only_one_gets_past_the_lock(monkeypatch):
    def make(world):
        monkeypatch.setattr("time.time", world.clock)     # so that locks of dead workers expire
        cache = diskcache.Cache(str(world.folder / "cache"), eviction_policy="none")

        def deliver(message, work):
            with diskcache.Lock(cache, "report", expire=600):
                if "sent" not in cache:
                    work()
                    cache["sent"] = True

        return deliver

    check_job(make, watch=[sys.modules[__name__], diskcache], seconds=60)
```

- A library has many lines, so give the check more `seconds`. The warning about lines where nobody was stopped is normal here.
- First read what the library promises. Many are made for the threads of one process that share one object. If each worker opens an object of its own, you are checking something else.
- A lock that belongs to a process, such as `fcntl` or `filelock`, needs [`processes=True`](#real-processes). With threads, a dead worker would keep it.
- Redis has its own clock, which the checker can't move, so the lock of a dead worker stays for its full real time. Give the lock a short time, or use `check_handler` or `check_rule` with `crashes=False`.

## Options

| Option | Default | |
|---|---|---|
| `limit` | none | No more tries than this, from 1 to 10 (`check_job`) |
| `must_finish` | `False` | Also checks that the job isn't lost once the crashes are over. Leave it out if you would rather lose a job than repeat it. Not with `limit` |
| `work_takes` | `0` | Up to how many seconds of `world.clock` the work takes |
| `crashes` | `True` | Whether workers may die (`check_handler`, `check_rule`) |
| `repeats` | `True` | Whether messages come again (`check_handler`) |
| `processes` | `False` | Whether workers are [real processes](#real-processes) (`check_handler`, `check_rule`) |
| `seconds`, `runs` | `10`, `2000` | It stops at whichever comes first |
| `seed` | none | Only this run, up to five times |
| `watch` | your files | The modules where workers may be stopped. By default it is every file under the current folder that isn't an installed package |
| `workers` | `3` | How many at once |

The last four work for every check. They return a report, such as `540 runs, 616 crashes, 526 times it was done or given out`. If these numbers are small, your code mostly waits. Give it more `seconds`, and shorter timeouts for its locks. `report.files` names the files where workers were stopped, and `report.errors` counts the times your code ended with an error of its own. If it never ends normally after the work, or never calls `work`, the check stops with an error, since then nothing was checked.

Nothing found, but was it looked for? The report answers that:

- `report.complete` says whether a worker was stopped once at every place of your code, one after the other. If the time ran out before that, you get a warning, `TooFewRuns`. It names the first few lines where nobody was stopped. To make it an error, use `pytest -W error::vow_check.TooFewRuns`. If the check is meant to be short, silence it with `ignore` instead of `error`.
- `report.missed` lists these lines, such as `shop.py:12`, in the functions that workers came to. If the check was complete, then no worker ever got there: mostly an `except` or an `if` that never came up. The checker says nothing about them. A function that nobody called isn't in the list.

When `deliver` returns without doing the work, the checker takes that as "not now": the queue may bring the message again. If your queue forgets a message once the handler returns, that is how a job gets lost, and `must_finish` doesn't see it.

## What it can't see

- **It searches, and doesn't prove.** Half of the runs go through the places to stop a worker one after the other, and half are up to chance. The judge is proved, except in `check_handler` and `check_rule`. Your code is only tested, though on far more orders of events than you would write down.
- **It stops workers between lines of your Python**, and before each database query that a line of yours sends, also from inside a library. They may die there too. That works for `sqlite3` and for clients that are written in Python. What happens inside other libraries it doesn't see. `watch` takes modules and packages.
- **All workers are threads of one process**, unless you pass [`processes=True`](#real-processes). So whatever belongs to a process is shared here: a `threading.Lock` (code that relies on it passes here, and fails with two processes), but also the pid, `fcntl.lockf`, and raw file descriptors, which a dead worker doesn't close. Code that tells workers apart by pid, or locks with `lockf`, looks broken here.
- **Each async worker has an event loop of its own**, as if in a process of its own. Code that is right only because everything runs in one loop looks broken here, such as a check and a write to a variable without an `await` in between. An `asyncio.Lock` or a connection pool that workers share is refused.
- **Threads that your code starts aren't stopped**, so a race among them stays hidden. If such a thread calls `work`, it counts for the delivery that started it, unless `work` was in a global: then it may count for another.
- **A death is an exception**, unless you pass `processes=True`, that `except Exception` doesn't catch. `finally` still runs, which it doesn't after a `kill -9`. So a lease that is freed in `finally` looks better here than it is.
- **Debuggers and coverage** use the same hook of Python. Lines that run in the workers don't count as covered.
- **macOS, Windows and ARM** can't run the proved programs. There, plain Python models of the same rules are the judge. They agree with the proved ones on 20,000 random histories for each core, and aren't proved. `vow_check.proved()` says which one you have.
