# vow-check

Can your queue handler do its work twice? `vow-check` finds out. It runs a few workers on your code, stops them at any line, lets them die, gives the same message to two of them at once, and asks a formally proved program whether what happened was allowed.

```sh
pip install vow-check
vow-check             # a demo that takes ten seconds
vow-check log x.jsonl # checks a log of what really happened
```

```python
from vow_check import check_job

def test_the_report_is_sent_once():
    def make(world):                     # fresh storage for each run
        db = connect(world.folder / "test.db")
        def deliver(message, work):      # your code handles one message of the queue
            handle(db, message.id, send=work, clock=world.clock)
        return deliver
    check_job(make)
```

If something can go wrong, the test fails and tells the story:

```text
The work was done twice at once.

  1. worker 1 gets message-1
  2. worker 1 does the work, try 1
       at handler.py:23  `send()`
  3. worker 2 gets message-1 as well
  4. worker 2 does the work AGAIN
       at handler.py:23  `send()`

To see it again, pass seed=11
```

- `check_job` is for what must not happen twice: payments, emails, calls to an LLM, anything with retries.
- `check_limit` is for what must not be given out more often than there is: coupons, places, licences.
- `check_refund` is for money that goes back: never more than was paid, also if the bank says nothing.
- `check_booking` is for what one customer at a time may have, with or without holds that end.
- `check_rule` takes a rule of your own.
- `vow-check log` finds double runs, overspent budgets and double bookings in a log or a CSV from your database.

It needs no Rattle, no compiler and no changes to your code. The proved programs come along and run on x86-64 Linux. On macOS, Windows and ARM, plain Python models of the same rules are the judge. Those are tested against the proved programs, and not proved themselves.

It searches at random, so "nothing found" is a good sign and not a proof. The judge is proved. Your code isn't.

[The guide](https://github.com/NotFully/vow/blob/main/docs/CHECK.md) · [How the proofs work](https://github.com/NotFully/vow) · Apache-2.0. Unofficial, and not affiliated with Anthropic.
