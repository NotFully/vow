# Rules for hosts

[Back to the README](../README.md) · **English** · [Русский](HOST.ru.md) · [简体中文](HOST.zh-CN.md) · [Español](HOST.es.md) · [Português](HOST.pt-BR.md) · [Deutsch](HOST.de.md)

A `vow` core only decides. Your service, the host, stores the commands, asks the core and performs the effects. The promises are proved for the core. These six rules keep them true for your users.

**1. Store the command and get its decision in one transaction, under a lock.** Otherwise two workers read the same history, and both send the money.

**2. Perform only the effect of your own command.** The others belong to whoever stored them.

**3. Name the source of each incoming command**, and store it once: the id of a webhook, with the kind of sender in front, so that one sender can't use up the name of another. That it came before doesn't mean that its effect was performed.

**4. Decide what a crash between deciding and performing means.** There are three cases:

| The effect | After a crash | Example |
|---|---|---|
| The other side doesn't know a repeated call | Never repeat it. Let a person look. | `refund` |
| A short call with an idempotency key | Repeat it under the same key, before anything newer and before the key expires | `order` |
| Work that takes time and may be done again | Tell the core that the try has failed, and let it decide on another | `work` |

Never treat work like a short call. A job that kills its worker would start again and again as the same try, and its limit would mean nothing.

**5. Let a stop or a revocation overtake.** It must not wait for older effects, and it calls off those that haven't begun. What has begun may have happened, so let a person look. Ask just before you perform an effect whether it still stands.

**6. Decide who may say what.** The core knows no people. A customer, a worker or an agent only asks. Your host picks the command, says what time it is, measures the cost, and lets only the right person approve, confirm or stop. Put only numbers that you have parsed yourself into a command. A line break in somebody's text would be another command. Check that there is one effect for each command.

## The journal

[`vow_journal.py`](../python/vow_journal.py) keeps rules 1 to 3 with SQLite, and helps with 4 and 5: `redo` says whether an effect may be repeated, `overtakes` is for a stop, and `begin` says whether an effect still stands.

```python
from vow_client import Core
from vow_journal import Journal

jobs = Journal("jobs.db", Core("job"), redo=False)  # each thread or program opens its own
jobs.tell("invoice 17", "job 3", "next").effect     # ("run", 1)
jobs.tell("invoice 17", None, "done 1").effect      # ("finished",)
```

This is the whole host of a job, from [`example_host.py`](../python/example_host.py). Hosts for a refund and an order are beside it.

```python
def work(journal, name, limit, do, lease):
    """Does a job, if it is free. Any number of workers may call it, as often as they like.

    `do(number)` does the work, and raises an exception if it can't. A worker that takes longer than `lease` seconds is
    taken for dead, and then somebody else may start while it is still at it. So give a lease that is long enough.
    """
    start = journal.started(name) or f"job {limit}"  # a new limit is only for new jobs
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
```

[`test_hosts.py`](../tests/test_hosts.py) kills the workers of this host with real signals, races them, and lets the bank and the shop fail. The hosts are tested, and not proved.

A person who confirms that no money was sent has to be sure of it: a slow call to the bank may still be under way.
