# vow-check

Does your code survive a crash, a repeated message and a race? `vow-check` finds out, and you write no rules for it. It runs a few workers on your code, stops them at any line and before database queries, lets them die, and sends messages twice. Then it compares the end with what the same messages leave when nothing goes wrong.

```sh
pip install vow-check
vow-check             # a demo that takes ten seconds
vow-check log x.jsonl # checks a log of what really happened
```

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

For money, bookings, approvals and jobs, a formally proved program is the judge:

- `check_job` is for what must not happen twice: payments, emails, calls to an LLM, anything with retries.
- `check_limit` is for what must not be given out more often than there is: coupons, places, licences.
- `check_refund` is for money that goes back: never more than was paid, also if the bank says nothing.
- `check_order` is for what is sent once it is paid: only once, for the full price, and not if it was cancelled.
- `check_booking` is for what one customer at a time may have, with or without holds that end.
- `check_approval` is for what needs a person's yes: a payout, a deployment, a tool that an agent calls.
- `check_subscription` is for what is charged each month: no period twice, and nothing after it was cancelled.
- `check_agent` is for the guard around an AI agent: its budget, a yes for what is dangerous, and a stop.
- `check_rule` takes a rule of your own.
- `vow-check log` finds double runs, overspent budgets and double bookings in a log or a CSV from your database.

It needs no Rattle, no compiler and no changes to your code. The proved programs come along and run on x86-64 Linux. On macOS, Windows and ARM, plain Python models of the same rules are the judge. Those are tested against the proved programs, and not proved themselves.

Workers are threads by default. With `processes=True`, in `check_handler` and `check_rule`, they are [real processes](https://github.com/NotFully/vow/blob/main/docs/CHECK.md#real-processes) that die by `kill -9` (not on Windows, which has no `fork`).

`world.proxy("localhost:5432")` stands between your code and its database, and [cuts the connection](https://github.com/NotFully/vow/blob/main/docs/CHECK.md#cut-connections): before a request arrives, or after `COMMIT` went through and before the answer. It works for Postgres, Redis and HTTP.

It goes through the places to stop one after the other, and tries more at random. "Nothing found" is a good sign and not a proof: the judge is proved, your code isn't. `check_handler` and `check_rule` have no proved judge. There it is a calm run of your own code, or your rule.

[The guide](https://github.com/NotFully/vow/blob/main/docs/CHECK.md) · [How the proofs work](https://github.com/NotFully/vow) · Apache-2.0. Unofficial, and not affiliated with Anthropic.
