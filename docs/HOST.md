# Rules for hosts

[Back to the README](../README.md) · **English** · [Русский](HOST.ru.md) · [简体中文](HOST.zh-CN.md) · [Español](HOST.es.md) · [Português](HOST.pt-BR.md) · [Deutsch](HOST.de.md)

A `vow` core only decides. Your service, the host, stores the commands, asks the core and performs the effects. The promises are proved for the core. These six rules keep them true for your users.

**1. Store the command and get its decision in one transaction, under a lock.** Otherwise two workers read the same history, and both send the money.

**2. Perform only the effect of your own command.** The others belong to whoever stored them.

**3. Name the source of each incoming command**, and store it once: the id of a webhook, with the kind of sender in front, so that one sender can't use up the name of another. That it came before doesn't mean that its effect was performed.

The same message can come again while its first delivery is still at work. If your claim on it asks only "is it held by this same message?", both go on, and a paid call goes out twice. A claim belongs to one worker, and not to a message. The `job` core has it right:

```python
jobs.tell("message 42", "job 3", "next").effect  # ("run", 1): the first delivery makes the paid call
jobs.peek("message 42", "job 3", "next")         # ("busy", 1): the same message again, meanwhile
```

**4. Decide what a crash between deciding and performing means.** There are four cases:

| The effect | After a crash | Example |
|---|---|---|
| The other side doesn't know a repeated call | Never repeat it. Let a person look. | `refund` |
| A short call with an idempotency key | Repeat it under the same key, before anything newer and before the key expires | `order`, `bill` |
| Work that takes time and may be done again | Tell the core that the try has failed, and let it decide on another | `work` |
| An action that can't be repeated, and that somebody may forbid until the last moment | Begin it once, and never again. Let a person look. | `act`, `guarded` |

**No answer doesn't mean that it didn't happen.** A timeout or a cut connection may come after the money has left. Treat it like a crash, and follow the same row of the table. Only a clear no from the other side is a no.

Never treat work like a short call. A job that kills its worker would start again and again as the same try, and its limit would mean nothing.

**5. Let a stop or a revocation overtake.** It must not wait for older effects, and it calls off those that haven't begun. What has begun may have happened, or may still happen, so let a person look. If the core says no to the stop, nothing is called off. Ask just before you perform an effect whether it still stands.

**6. Decide who may say what.** The core knows no people. A customer, a worker or an agent only asks. Your host picks the command, says what time it is, measures the cost, and lets only the right person approve, confirm or stop. Put only numbers that you have parsed yourself into a command. A line break in somebody's text would be another command. Check that there is one effect for each command.

## The journal

[`vow_core.Journal`](../python/vow_core/journal.py) keeps rules 1 to 3 with SQLite, and helps with 4 and 5: `redo` says whether an effect may be repeated, `overtakes` names the answer that means yes to a stop, `performs` names the effects that your host performs, so that `undone` shows them even if a crash came before `begin`, and `begin` says whether to perform an effect now. `undone`, `overtaken` and `declined` list what a person has to look at.

Install it with `pip install vow-core`, or `pip install "vow-core[postgres]"` for the one in Postgres.

```python
from vow_core import Core, Journal

jobs = Journal("jobs.db", Core("job"), redo=False)  # each thread or program opens its own
jobs.tell("invoice 17", "job 3", "next").effect     # ("run", 1)
jobs.tell("invoice 17", None, "done 1").effect      # ("finished",)
```

SQLite keeps the journal on one machine, and locks the whole file. For workers on many machines, [`vow_core.postgres`](../python/vow_core/postgres.py) keeps the same journal in Postgres, with psycopg 3, and locks only the job or order at hand, so the others go on:

```python
import psycopg
from vow_core.postgres import PostgresJournal

db = psycopg.connect("postgresql://...", autocommit=True)  # each thread or program opens its own
jobs = PostgresJournal(db, Core("job"), redo=False)
```

If the connection is lost, nobody knows whether the last call was stored. So catch the error, open a new journal and start the host again from its beginning, as after a crash. A Postgres with `synchronous_commit = off` is refused, since it may forget a decision after the money has left. The same can happen when an asynchronous replica takes over.

This is the whole host of a job, from [`example_host.py`](../python/example_host.py). Hosts for a refund, an order, a subscription, an approval, an agent, a booking and a stock are beside it. The one for a booking holds several seats together, or none.

```python
def work(journal, name, limit, do, lease):
    """Does a job, if it is free. Any number of workers may call it, as often as they like.

    `do(number)` does the work, and raises an exception if it can't. A worker that takes longer than `lease` seconds is
    taken for dead, and then somebody else may start while it is still at it. So give a lease that is long enough.
    """
    start = journal.start(name, f"job {limit}")  # a new limit is only for new jobs
    while True:
        effect = journal.peek(name, start, "next")
        if effect[0] == "busy" and journal.age(name, ("run", effect[1])) > lease:
            journal.tell(name, None, f"failed {effect[1]}")
            continue
        if effect[0] != "run":
            return effect  # busy, finished or give_up, and nothing was stored
        effect = journal.tell(name, start, "next").effect
        if effect[0] != "run":
            continue  # another worker was faster
        try:
            do(effect[1])
        except Exception:
            return journal.tell(name, None, f"failed {effect[1]}").effect
        return journal.tell(name, None, f"done {effect[1]}").effect


def act(journal, name, do):
    """Does an action once somebody has said yes. The answer is what to show: a question, or that it is done.

    If this dies, the yes is used up, and nothing is done again: `journal.undone()` says what may be half done.
    For that the journal needs `performs={"execute"}`.
    """
    decision = journal.tell(name, "approval", "run")
    if decision.effect[0] != "execute":
        return decision.effect
    if not journal.begin(decision):
        return ("called off",)
    do()
    journal.finish(decision)
    return ("done",)


def revoke(journal, name):
    """Calls the action off. The answer is what had begun by then, and may happen all the same."""
    journal.tell(name, "approval", "revoke", overtakes="revoked")
    return journal.overtaken(name)
```

[`test_hosts.py`](../tests/test_hosts.py) kills the workers of this host with real signals, races them, and lets the bank and the shop fail. The hosts are tested, and not proved.

A person who confirms that no money was sent has to be sure of it: a slow call to the bank may still be under way.

The lease of a job is only as good as the clock. If the clock jumps ahead, a second worker may start beside a healthy one, and if it jumps back, a dead one is noticed later.
