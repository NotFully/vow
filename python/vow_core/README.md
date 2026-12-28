# vow-core

Small programs that decide what your service may do, such as whether to send a refund or start a job again. Each is written in [Rattle](https://github.com/anthropics/rattle), and what it promises is formally proved. A journal in SQLite or Postgres keeps their decisions, so a crash, a repeated message or a second worker doesn't make your service do the same thing twice.

```python
from vow_core import Core, Journal

jobs = Journal("jobs.db", Core("job"), redo=False)  # each thread or program opens its own
jobs.tell("invoice 17", "job 3", "next").effect     # ("run", 1): do it, this is the first try of three
jobs.tell("invoice 17", None, "next").effect        # ("busy", 1): another worker is at it
jobs.tell("invoice 17", None, "done 1").effect      # ("finished",)
```

For workers on many machines, install `vow-core[postgres]`:

```python
import psycopg
from vow_core import Core
from vow_core.postgres import PostgresJournal

db = psycopg.connect("postgresql://...", autocommit=True)  # each thread or program opens its own
jobs = PostgresJournal(db, Core("job"), redo=False)
```

The cores are `agent`, `approval`, `booking`, `coupon`, `job`, `order`, `refund`, `stock` and `subscription`. [The list of what each one promises](https://github.com/NotFully/vow#readme) is in the repository.

A core only decides, and your service does the rest. Read [the rules for hosts](https://github.com/NotFully/vow/blob/main/docs/HOST.md) before you write one, and start from [a complete example](https://github.com/NotFully/vow/blob/main/python/example_host.py). The logic of the cores is proved. The journal and the examples are tested, by killing and racing them, and not proved.

## Where it runs

On Linux and macOS, both x86-64 and ARM, with Python 3.9 or newer. What is proved differs:

- **On x86-64 Linux** the proof is about the program itself, the file that runs.
- **On a Mac and on ARM Linux** only the logic is proved. Rattle can't build programs for them, so the ordinary Rust compiler builds these from the same proved code. That step is tested and not proved: before each release they have to answer the same as the proved programs, byte for byte, on about 100,000 random histories for each core.

`vow_core.proved()` says whether you have the proved programs, and `python -m vow_core` asks each program how it was built.

This project is unofficial, and isn't affiliated with Anthropic.
