# Checking your own code

`vow-check` looks for ways to make your code do something twice. It runs a few workers on it, stops them at any line, lets them die, repeats messages, and asks a [proved](../README.md) core about everything that happened. You don't need Rattle for this, or a compiler.

```sh
pip install vow-check
vow-check                # a demo
```

**Contents:** [What must not happen twice](#what-must-not-happen-twice) · [What there is only so much of](#what-there-is-only-so-much-of) · [Reading the story](#reading-the-story) · [Leases and clocks](#leases-and-clocks) · [Options](#options) · [What it can't see](#what-it-cant-see)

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
- `world.folder` is an empty folder, new for each run. For Postgres or Redis, empty your tables in `make`.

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

## Reading the story

The story is the shortest one that it found. `stands still` says where a worker was stopped while the others went on, and that is often the line to look at. `seed=` brings the same run back. Threads and databases have a will of their own, so it may take a second try.

| It says | It means |
|---|---|
| twice at once | A second worker did the work while the first was still at it |
| again after the job was done | Your code returned normally after the work, and later did it once more |
| more often than the limit allows | You passed `limit`, and there were more tries |
| got stuck | With `must_finish`: the work never went well, and nobody does it any more |

A try that crashed may be repeated. Between the work and noting it, a worker can always die, and then somebody has to do it again. Only the other side can prevent that, if it takes an idempotency key.

## Leases and clocks

Let your code take the time from `world.clock`. It works like `time.time`, and the checker moves it on by minutes or days when nobody is at work. With the real time, a lease never ends during a test, and what happens afterwards is never tested.

```python
handle(..., now=world.clock)                                  # if your code takes a clock
monkeypatch.setattr(mailer.time, "time", world.clock)          # if it doesn't
```

`world.sleep` waits on that clock, and not for real. Pauses between retries go faster with it, and a sleep of more than 30 real seconds looks like a hang.

A lease that is shorter than the work lets a second worker in. To test that, say how many seconds the work can take: `check_job(make, work_takes=600)`. If a thread of yours renews the lease, leave `work_takes` out, since it can't keep up with this clock.

## Options

| Option | Default | |
|---|---|---|
| `limit` | none | No more tries than this, from 1 to 10 (`check_job`) |
| `must_finish` | `False` | Also checks that the job isn't lost once the crashes are over. Leave it out if you would rather lose a job than repeat it. Not with `limit` |
| `work_takes` | `0` | Up to how many seconds of `world.clock` the work takes |
| `seconds`, `runs` | `10`, `2000` | It stops at whichever comes first |
| `seed` | none | Only this run |
| `watch` | your files | The modules where workers may be stopped. By default it is every file under the current folder that isn't an installed package |
| `workers` | `3` | How many at once |

They return a report, such as `540 runs, 616 crashes, 526 times it was done or given out`. If these numbers are small, your code mostly waits. Give it more `seconds`, and shorter timeouts for its locks. `report.files` names the files where workers were stopped, and `report.errors` counts the times your code ended with an error of its own. If it never ends normally after the work, or never calls `work`, the check stops with an error, since then nothing was checked.

When `deliver` returns without doing the work, the checker takes that as "not now": the queue may bring the message again. If your queue forgets a message once the handler returns, that is how a job gets lost, and `must_finish` doesn't see it.

## What it can't see

- **It searches, and doesn't prove.** The judge is proved. Your code is only tested, though on far more orders of events than you would write down.
- **It stops workers between lines of Python**, and not inside a line or a library. `watch` takes modules and packages.
- **All workers are threads of one process.** So whatever belongs to a process is shared here: a `threading.Lock` (code that relies on it passes here, and fails with two processes), but also the pid, `fcntl.lockf`, and raw file descriptors, which a dead worker doesn't close. Code that tells workers apart by pid, or locks with `lockf`, looks broken here.
- **Threads that your code starts aren't stopped**, so a race among them stays hidden. If such a thread calls `work`, it counts for the delivery that started it, unless `work` was in a global: then it may count for another.
- **A death is an exception** that `except Exception` doesn't catch. `finally` still runs, which it doesn't after a `kill -9`. So a lease that is freed in `finally` looks better here than it is.
- **Debuggers and coverage** use the same hook of Python. Lines that run in the workers don't count as covered.
- **macOS, Windows and ARM** can't run the proved programs. There, plain Python models of the same rules are the judge. They agree with the proved ones on 20,000 random histories for each core, and aren't proved. `vow_check.proved()` says which one you have.
